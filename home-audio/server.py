#!/usr/bin/env python3
"""Home Audio entry point; retain the existing service and test imports."""

from home_audio.controller import Controller as Controller
from home_audio.http import main
from home_audio.http import make_handler as make_handler
from home_audio.transport import local_ip as local_ip
from home_audio.types import ZERO as ZERO
from home_audio.types import Error as Error

if __name__ == "__main__":
    main()
