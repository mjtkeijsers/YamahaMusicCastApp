import logging
import time
import uuid

from .devices import DeviceController, clients
from .types import ZERO, Error, Topology

LOGGER = logging.getLogger(__name__)
MAX_GROUP_NAME_BYTES = 128


def fit_group_name(name: str, suffix: str = "") -> str:
    """Respect Yamaha's UTF-8 byte limit while preserving the room count."""
    budget = MAX_GROUP_NAME_BYTES - len(suffix.encode("utf-8"))
    return name.encode("utf-8")[:budget].decode("utf-8", errors="ignore") + suffix


class GroupController(DeviceController):
    def name_group(
        self, leader: str, peers: list[str], name: str | None = None
    ) -> None:
        """Best effort: a cosmetic name failure must never undo a working group."""
        count = len(set(peers) - {leader})
        if not count:
            label = ""  # Restore Yamaha's default name when the group disappears.
        elif name:
            label = fit_group_name(name)
        else:
            suffix = f" +{count} ruimte" + ("s" if count != 1 else "")
            label = fit_group_name(self.cfg["devices"][leader]["name"], suffix)
        try:
            self.api(leader, "dist/setGroupName", body={"name": label})
        except Error as exc:
            LOGGER.warning("Group name update failed for %s: %s", leader, exc)

    def resync(self, leader: str, peers: list[str]) -> str:
        # Keep a preset name only when it matches the existing group membership.
        self.known(leader)
        top = self.topology()
        current = top[leader]
        name = current.get("group_name")
        named_presets = {
            fit_group_name(p["name"])
            for p in self.cfg.get("presets", [])
            if p["mode"] == "linked"
        }
        if set(peers) == set(self.cfg["devices"]) - {leader}:
            named_presets.add("Hele huis")
        preserve = (
            isinstance(name, str)
            and name in named_presets
            and current.get("role") == "server"
            and set(clients(current)) - {leader} == set(peers)
        )
        return self.group(leader, peers, name=name if preserve else None)

    def detach(self, targets: list[str], top: Topology) -> int:
        """Remove whole affected groups, refuse if topology is incomplete."""
        groups = {
            top[ip].get("group_id") for ip in targets if top[ip].get("role") != "none"
        }
        groups -= {None, "", ZERO}
        plans = []
        for gid in groups:
            servers = [
                ip
                for ip, d in top.items()
                if d.get("group_id") == gid and d.get("role") == "server"
            ]
            if len(servers) != 1:
                raise Error("Groepsleider onbekend. Ontkoppel eerst in MusicCast.")
            server = servers[0]
            peers = set(clients(top[server])) | {
                ip
                for ip, d in top.items()
                if d.get("group_id") == gid and d.get("role") == "client"
            }
            if not peers <= top.keys():
                raise Error(
                    "Groep bevat onbekende apparaten. Ontkoppel eerst in MusicCast."
                )
            plans.append((server, peers))
        for server, peers in plans:
            for ip in peers:
                if top[ip].get("role") == "client" and top[ip].get("group_id") == top[
                    server
                ].get("group_id"):
                    self.api(
                        ip,
                        "dist/setClientInfo",
                        body={"group_id": "", "zone": ["main"]},
                    )
            self.api(server, "dist/setServerInfo", body={"group_id": ""})
            self.name_group(server, [])
        return len(plans)

    def group(self, leader: str, peers: list[str], name: str | None = None) -> str:
        self.known(leader)
        peers = list(dict.fromkeys(peers))
        if not peers or leader in peers or len(peers) > 9:
            raise Error("Kies minstens één andere ruimte.")
        for ip in peers:
            self.known(ip)
        if not self.ready(leader)["link_server"]:
            raise Error("Dit apparaat kan geen groepsleider zijn.")
        top = self.topology()
        self.detach([leader, *peers], top)
        remaining = self.topology()
        count = sum(
            1 + len(clients(d)) for d in remaining.values() if d.get("role") == "server"
        )
        for ip in [leader, *peers]:
            if self.ready(ip)["status"]["power"] != "on":
                self.setting(ip, "power", "on")
        time.sleep(0.6)
        gid = uuid.uuid4().hex.upper()
        touched = []
        try:
            for ip in peers:
                touched.append(ip)
                self.api(
                    ip,
                    "dist/setClientInfo",
                    body={
                        "group_id": gid,
                        "zone": ["main"],
                        "server_ip_address": leader,
                    },
                )
            self.api(
                leader,
                "dist/setServerInfo",
                body={
                    "group_id": gid,
                    "zone": "main",
                    "type": "add",
                    "client_list": peers,
                },
            )
            self.api(leader, "dist/startDistribution", {"num": count})
        except Exception as e:
            for ip in touched:
                try:
                    self.api(
                        ip,
                        "dist/setClientInfo",
                        body={"group_id": "", "zone": ["main"]},
                    )
                except Error:
                    pass
            try:
                self.api(leader, "dist/setServerInfo", body={"group_id": ""})
            except Error:
                pass
            raise Error(f"Groeperen mislukt; opruimen geprobeerd: {e}") from e
        self.name_group(leader, peers, name)
        return "Groepsopdracht verzonden. Controleer de Link-status en luister of alles gelijk loopt."

    def quick_link(self, leader: str, peer: str, remove: bool = False) -> str:
        self.known(leader)
        self.known(peer)

        if leader == peer:
            raise Error("Kies een andere ruimte.")

        top = self.topology()
        master = top[leader]
        gid = master.get("group_id")
        existing = set(clients(master)) - {leader}

        if master.get("role") not in ("server", "none"):
            raise Error("Groepsleider is zelf gekoppeld.")

        if master.get("status") in ("building", "deleting"):
            raise Error("Wacht tot de groep gereed is.")

        if not existing <= top.keys():
            raise Error("Groep bevat onbekende apparaten.")

        count = sum(
            len(set(clients(d)) - {ip})
            for ip, d in top.items()
            if d.get("role") == "server"
        )

        if remove:
            if master.get("role") != "server" or peer not in existing:
                raise Error("Deze ruimte is niet gekoppeld.")

            if top[peer].get("role") == "client":
                if top[peer].get("group_id") != gid:
                    raise Error("Ruimte zit in een andere groep.")
                self.api(
                    peer, "dist/setClientInfo", body={"group_id": "", "zone": ["main"]}
                )

            remaining = existing - {peer}

            if remaining:
                self.api(
                    leader,
                    "dist/setServerInfo",
                    body={
                        "group_id": gid,
                        "zone": "main",
                        "type": "remove",
                        "client_list": [peer],
                    },
                )
                self.api(leader, "dist/startDistribution", {"num": count})
            else:
                self.api(leader, "dist/setServerInfo", body={"group_id": ""})

            self.name_group(leader, list(remaining))
            return "Ruimte ontkoppeld."

        if peer in existing:
            return "Ruimte is al gekoppeld."

        owners = [
            ip
            for ip, d in top.items()
            if d.get("role") == "server" and peer in clients(d)
        ]

        if owners or top[peer].get("role") != "none":
            raise Error("Ontkoppel eerst de andere groep.")

        if not self.ready(leader)["link_server"]:
            raise Error("Apparaat kan geen groepsleider zijn.")

        for ip in [leader, peer]:
            if self.ready(ip)["status"]["power"] != "on":
                self.setting(ip, "power", "on")
                time.sleep(0.8)

        if master.get("role") != "server":
            gid = uuid.uuid4().hex.upper()

        try:
            self.api(
                peer,
                "dist/setClientInfo",
                body={"group_id": gid, "zone": ["main"], "server_ip_address": leader},
            )
            self.api(
                leader,
                "dist/setServerInfo",
                body={
                    "group_id": gid,
                    "zone": "main",
                    "type": "add",
                    "client_list": [peer],
                },
            )
            self.api(leader, "dist/startDistribution", {"num": count})

        except Error as e:
            try:
                self.api(
                    peer, "dist/setClientInfo", body={"group_id": "", "zone": ["main"]}
                )

                current = self.api(leader, "dist/getDistributionInfo")
                if peer in clients(current):
                    if existing:
                        self.api(
                            leader,
                            "dist/setServerInfo",
                            body={
                                "group_id": gid,
                                "zone": "main",
                                "type": "remove",
                                "client_list": [peer],
                            },
                        )
                        self.api(leader, "dist/startDistribution", {"num": count})
                    else:
                        self.api(leader, "dist/setServerInfo", body={"group_id": ""})
            except Error:
                pass

            raise Error("Link mislukt; herstel geprobeerd: " + str(e)) from e

        self.name_group(leader, [*existing, peer])
        return "Ruimte toegevoegd aan de groep."
