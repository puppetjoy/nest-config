# Historical Camofox migration plan for Hermes browser and secure-browser surfaces

The [previous cutover note](https://gitlab.joyfullee.me/nest/config/-/blob/f31df4d9d5d65a27f0d488ae662cd0afe84956fc/docs/hermes-firefox-browser-feasibility.md)
is historical, including its mutable image tag. For current operation, see
[the Camofox REST surface](camofox-browser-surfaces.md) and
[the persistent Firefox/KasmVNC bridge](firefox-secure-browser-bridge.md).

The old recommendation to make the secure browser a Camofox/noVNC service is no
longer active guidance. Do not use this historical plan to add a Camofox REST API
at `browser.eyrie`, to expose raw CDP/WebDriver/VNC endpoints to models, or to
repoint final-purchase execution away from the reviewed Firefox secure-browser
bridge.
