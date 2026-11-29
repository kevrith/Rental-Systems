# Dark mode

**Switched off.** The app is light only, as set out in
`docs/superpowers/specs/2026-11-28-professional-ui-design.md`. There is no theme
button, and a saved `rentflow-theme` value is ignored.

Some components still carry `dark:` classes. They do nothing, because no code
adds the `.dark` class. The `@custom-variant dark` line in `src/index.css` must
stay: without it those classes would follow the device setting, which showed
white pages with dark cards and unreadable values on phones in dark mode.

Bringing dark mode back means styling every screen first, then adding a way to
set the class. `src/test/ui-standard.test.ts` fails if either half returns by
accident.
