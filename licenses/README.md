# Third-party license texts

This directory holds license texts for third-party components that are
relevant when redistributing `triweb` or compiled `triweb` binaries:

| File | Component | Why included |
| --- | --- | --- |
| [`Apache-2.0.txt`](Apache-2.0.txt) | Goose language/toolchain and generated Goose runtime | A compiled `triweb` binary contains Goose runtime support code (`goose_runtime.c`); distributing the binary should include a copy of Apache-2.0. |
| [`curl-LICENSE.txt`](curl-LICENSE.txt) | libcurl (`libcurl.so.4`) | `net.c` loads libcurl dynamically at runtime. The library itself is not bundled, but this notice is included for completeness and for environments that repackage the binary with libcurl. |

The project's own license is [`../LICENSE`](../LICENSE) (MIT).

SearXNG (AGPL-3.0-or-later) is **not** bundled in this repository or in the
`triweb` binary. The optional companion script fetches an upstream SearXNG
checkout under your home directory; see [`../THIRD_PARTY_NOTICES.md`](../THIRD_PARTY_NOTICES.md)
and [`../docs/LICENSE_REVIEW.md`](../docs/LICENSE_REVIEW.md). If you redistribute
SearXNG, include its license and comply with AGPL-3.0-or-later, including source
availability obligations for modified versions used over a network.

This directory is not legal advice; see the scope note in
[`../docs/LICENSE_REVIEW.md`](../docs/LICENSE_REVIEW.md).
