# Repository conventions

- Keep the application local-first, with no new runtime dependencies unless justified.
- For every user-visible change, update all five languages (Dutch, English, German,
  French, Traditional Chinese) in `home-audio/static/translations.json` in the same commit.
  Use `data-i18n` / localized accessibility attributes for HTML and `t()` for JavaScript.
  Add static and parameterized controller messages to the server catalogue.
  Do not translate user-defined names, station/album metadata, or Yamaha API identifiers.
- Preserve placeholder names in every locale. Test the updated UI at mobile widths,
  including long German/French text, and keep native OS dialogs distinct from app content.
- Run `make lint` and `make test` before committing. Maintain the 80% minimum Python
  branch-coverage threshold and add meaningful regression tests for new business logic.
- Document changes in English in the README. Keep application version and uv.lock aligned.
