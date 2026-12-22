# Third-party notices

`triweb` itself is MIT-licensed (see `LICENSE`). The project interoperates with
the following third-party software and services at runtime or during optional
companion setup. They are not bundled into the `triweb` binary.

| Component | License / terms | How it is used |
| --- | --- | --- |
| [Goose](https://github.com/block/goose) (language/toolchain) | Apache-2.0 (toolchain; no Goose runtime code is bundled in the built binary beyond compiled source) | Source language and native compiler used to build `triweb` and `net.c`. |
| [libcurl](https://curl.se/libcurl/) (`libcurl.so.4`) | curl license (MIT-like) | Loaded dynamically by `net.c` at runtime for HTTP(S) transport. No libcurl source is vendored. |
| [SearXNG](https://github.com/searxng/searxng) | AGPL-3.0-or-later | Optional self-hosted metasearch companion installed by `scripts/searxng.sh` under `~/.local/share/triweb`. Not linked or bundled with `triweb`. If you redistribute a SearXNG checkout, comply with AGPL-3.0-or-later. |
| DuckDuckGo HTML and Lite endpoints | DuckDuckGo service terms | Optional keyless web search backends queried by `triweb`. No DuckDuckGo code is bundled. |
| [OpenCode](https://github.com/sst/opencode) | MIT | Host application for the optional typed plugin `opencode-plugin/index.ts` (installed as `~/.config/opencode/plugins/triweb.ts`). |
| [CloakBrowser](https://github.com/CloakHQ/cloakbrowser) | MIT | Consulted as the anti-bot design reference for v1.1 (coherent browser profiles, session-cookie continuity, block-page detection, optional proxy). No code, Chromium binary, license key or runtime is bundled or executed. |

SearXNG itself queries third-party search engines under their own terms and
licenses. Operators are responsible for complying with those terms and with
applicable law when using a self-hosted instance.
