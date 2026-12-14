# Git history rewrite, 2026-12-14

## Why

Before the repository is made public, two things were removed from its history:

- a personal email address in the author and committer fields of 20 early commits (2026-09-27 to 2026-10-06). It was replaced with the owner's GitHub noreply address, the one the other 79 commits already used;
- `fra-update-2026-09-29.bundle`, a git bundle committed by accident in `0e28f7a` and deleted in `826b547`. It carried copies of commit metadata, so it was removed from every revision.

Nothing else changed: author and committer names, timestamps and time zones, commit messages, parent relationships and every other file are identical. The file tree of the rewritten tip before the follow-up commit (B1, `23e4aaa`) is identical to that of the original `9d0b288`; the follow-up commit (`395a0b7`) then intentionally changed seven files (the test hash, this document, two pointers to it and the local-path placeholders), so the current tree is not identical to the original.

## How

- Tool: `git-filter-repo` 2.47.0 (a one-off tool, not a project dependency), run in a fresh clone of `master`.
- Options: an email callback that replaces only an exact byte-for-byte match of the one address, `--path fra-update-2026-09-29.bundle --invert-paths`, `--prune-empty never`, `--prune-degenerate never`, `--preserve-commit-hashes`, `--replace-refs delete-no-add`.
- Result: 99 commits rewritten, none dropped; one root and one merge, as before. `826b547` is now an empty commit (it only deleted the bundle). Only `0e28f7a` changed its tree.
- Rewritten tip before the follow-up commit (B1): `23e4aaa5877aa023962dad76ec78063bfcc63459`.
- Commit messages were not changed, so hashes quoted inside them refer to the original history.

## Effects

- **Every commit hash changed.** Commit hashes cited in the documentation, the evaluation results (including file names such as `…-d08766d-…json`), the S3 manifest and code comments refer to the original history; use the table below. Frozen evidence was not edited.
- **CI run IDs and branch names** cited in the documentation (for example run `48849512058`) belong to the original repository, which was renamed to `financial-research-agent-archive` on GitHub and remains private (it was not set to GitHub's archived, read-only state). The rewritten repository contains `master` and the three tags only.
- **Signatures:** these 9 commits were SSH-signed; rewriting removes signatures, so their rewritten versions are unsigned: `7c3baec` → `5ede8b1`, `c77d1c7` → `5554381`, `fcc5c46` → `8ba5021`, `0b28913` → `0ef60b8`, `70dd9a1` → `8166600`, `c7a9601` → `0894ff9`, `8acd4ef` → `0b5930f`, `a218264` → `43e4ac5`, `8455136` → `9ae6b8d`.
- **Test reference:** `tests/integration/test_evaluator_v3.py` reads `evals/cases` at `83e0332`, now `855f50f`.

## Tags

| Tag | Original target | Rewritten target |
|---|---|---|
| `phase1-baseline-v1` | `87fabcef258e302ee3b062e552d8b571a6a5ee6c` | `8c99995f0725015b295055831f0d254a0a9af012` |
| `phase1-baseline-v2` | `7e6f46148d9b57c054294e3daf0532fa79b5a9d5` | `2eb3853ca261d9d24ec36abb50cf77a1037ff2ae` |
| `phase2.5-complete` | `9bb10ed056ca76ea0c767d9c0d169647689bdc7b` | `910f8edff38e388098a76df049279c6a87417268` |

For the annotated tag `phase2.5-complete` the hashes are of the tag objects; it points to the rewritten image of `157dc8a`.

## Commit map (oldest first)

| # | Original | Rewritten | Subject |
|---|---|---|---|
| 1 | `7c3baece44611a74cb5d918d2a3f37971cfff995` | `5ede8b1c74aed0392c697d70abb3f2f05826d598` | Phase 1: project skeleton, ADRs, and the data layer (HTTP, EDGAR, company resolution) |
| 2 | `c77d1c788f1d492d9d3253ff1c3395bb0d7ea332` | `5554381a8da261d237b085abd7a951ccaba22158` | Phase 1: formula registry and the OpenAI-compatible LLM adapter with structured output |
| 3 | `fcc5c46e417930fc4ebfb21f032e153a0728a30a` | `8ba5021b3025dee43cf69705e1f3089ed7ecc6e4` | Phase 1: planâ†’executeâ†’write workflow, grounding validator, bilingual renderer, trace and CLI |
| 4 | `0b2891300411c3220ea3ddcf9eb70708d09bc0fd` | `0ef60b89dd284382872beb9a58384b4b47ac9794` | Phase 1: eval cases, eval checker and runner, offline full-stack test |
| 5 | `70dd9a1800fc32195091532e5a52284497295a6f` | `81666006c9d6a6f0192c92da4322f0c109f91c1f` | Phase 1: README, architecture, learning notes, progress log, license |
| 6 | `c7a9601295bb6dd7a6ee4fbb76714367a633f64d` | `0894ff94341d5f566e11de1064a04191716bad0b` | Lint fixes; optional ruff config |
| 7 | `0e28f7a8ed8ec19105da1266b747e6d7171ba50a` | `75087d069d00da77a1071ed955c86dd7499e0941` | update |
| 8 | `826b547ff3bc8162f2fa22259379cb0d21210993` | `34dfb3c850e06fd354a51f7ae33b8454f51b8724` | "Fix" |
| 9 | `8acd4ef662e882de4b1d5f23d99410e5c519332a` | `0b5930f360315321d50aed73e67033bfd437aac7` | ADR-0006: value vintage policy; reports state that values are as most recently reported |
| 10 | `a218264ed8fd876c9044358d02840b344ba166d6` | `43e4ac504be93bb41e54dbd52af3580ddf2f1f7c` | Regression: golden-run recorder and offline replay tests; live-validation questions as eval cases |
| 11 | `8455136edc071e9a7bbebf60878e177a6289df0f` | `9ae6b8d411251aba14f6f7c28bcf888bb990ed7a` | Phase 2 design proposal; progress log with live validation evidence; docs updated |
| 12 | `917716ce1ebe29ba83813e3c1b4a0df6ed4e9fb9` | `8dda0340f3bc2bb9a7ed77e3be59430ca3a80558` | Merge branch 'master' of ../fra-update-2026-09-29.bundle |
| 13 | `f6fad0a46629f7738d305f86d78909773df3c3d9` | `9e1a7c96a3ac2255c3777c894dd45396649b179a` | Freeze Phase 1 evaluation baseline |
| 14 | `87fabcef258e302ee3b062e552d8b571a6a5ee6c` | `8c99995f0725015b295055831f0d254a0a9af012` | Phase 1 baseline: eval results, per-case report, baseline analysis |
| 15 | `9ed45cf907d036c20bfb52955f69c16606d24d74` | `83e01aef11974c2ccb91b8abba5bb1e5bead0d6e` | test: document and reproduce date checker bug |
| 16 | `b2981cc65d78e703f8404cf189f5bf39486ca21c` | `09b793a44c00398cff26a0672abcb35668da2b7d` | fix: validate dates separately from financial numbers |
| 17 | `f808926d0b19ef941fb47552d979116af2d5e6f2` | `4e8daa32e4ac1619a1e293a2617b73e796bd7c2e` | docs: version corrected phase 1 evaluator |
| 18 | `d08766df579dafa6f19ac70107af4ceecce71cd3` | `5d653febf62bf0bc083a68c56ec22b4ba155e090` | docs: version corrected phase 1 evaluator |
| 19 | `7e6f46148d9b57c054294e3daf0532fa79b5a9d5` | `2eb3853ca261d9d24ec36abb50cf77a1037ff2ae` | Record corrected Phase 1 baseline v2 |
| 20 | `3d5dc790a6dccc84dcc5a705ae71b19e244ec597` | `93b29ec7291fbe8b60387fdc9b84bab3a4778c0d` | Phase 2 ready |
| 21 | `e7a7fe71ac238110c12798941bca18b187f4b45f` | `82245cae80ec5baddc9f17fdc23c1b18c35c59b5` | feat: tool-calling types and OpenAI-compatible adapter support |
| 22 | `5845e26faaab17c1f62ff15ffc421dc956a3bad1` | `4b7a00af7244814a0817324f996faa35e71ebff4` | test: live tool-calling probe and recorded provider contract |
| 23 | `be637105720f0bfb6355f67c5c0959de112ea9b5` | `4efd44baaf15dfcf7ec1c5c1c3101c87e740bfce` | docs: Phase 2 step 1 - PHASE-2 amendments, learning notes, progress |
| 24 | `ddaeaaaf0155d6afa1191a2c1817deb5ac79b1ec` | `83adb6311fa1d0fd53df926f8e19925baeaba2c2` | feat: tool registry and three data tools |
| 25 | `68fb21f85a7ca4ee72878fbbe9e8e37fad9e4915` | `e0f8a074850fadaf5342e8afdc332912c58e555a` | test: live tool-schema probe and recorded schema contract |
| 26 | `dcabc63d229d83ae333073841257edabf80dba22` | `95286ad474caa546e16b20e9e0cb74f613bcca26` | docs: Phase 2 step 2 - registry design as built, learning notes, progress |
| 27 | `909a9e7295500b4f838db92f6acf05df17f44a26` | `ef52c889141f3564145e90aab2bb1a58c7f9522a` | Phase 2 Step 3: research state and deterministic assembly |
| 28 | `89808cc75015ae5bad10563bd570063d65ad8616` | `4da8a7bff6ba8fb596e9797c42108a9954bbc2f7` | Pre-Step 4: drop reasoning_effort only on an explicit provider rejection |
| 29 | `34547c5e8d328a6e79ffdbcf6cdb95f2373dc02b` | `886699322daaa2b9b59e761863b8b49127aaaaf7` | Record the live reasoning_effort probe and what it showed |
| 30 | `922b7147b259ddf0ac2ff82be3d808664704700e` | `d2e23e7b71a705f56f5d3d9263c9b3c9acfbaf02` | Pre-Step 4: reasoning_effort A/B evidence; not sent unless configured |
| 31 | `c7acf18d350eb756534b8fb5f956d8efa1731fde` | `192f3af6587b08238cf2beafd51d5edc2e844a5c` | feat(agent): implement and validate Phase 2 Step 4 agent loop |
| 32 | `83e0332cc7e642b22598506be9c63a7e9adcaab5` | `855f50f192a9607202b590302f3836076eb32fb3` | feat(agent): add CLI mode selection and agent result rendering |
| 33 | `df1b49a0c12e636c9a2b5eaf0b7a6dc194247b83` | `e965befb7d1de587802e06cccd25e9a172279bc1` | feat(evals): evaluator 3 and evaluation campaigns for workflow vs agent |
| 34 | `66d368e377a966d8da306524e3581c67bb695740` | `91d010f6086c0f5713f3f1a6b759283f71d9019d` | Phase 2 Step 6: complete live workflow-agent evaluation |
| 35 | `1ad8908c199d562a1f8eb59f2cde70ddb8e7327a` | `73b776b1598a603dd95c69299da2680c842ec68e` | Phase 2 Step 7: document agent architecture and default-mode decision |
| 36 | `508da3c1ed544e710c3e0ea44baf2d596ea7cdc3` | `d9677a7f15c2a78219fb0bf41bb9e7f331843c14` | Phase 2.5 Stage 1: ADR-0009 and chat context composition |
| 37 | `5f63126f48931d5acef0054e8adc40c0545a1ca8` | `3232fb43bee2589bd35489a49501ef9827b40a8e` | Phase 2.5 Step 2: fra chat with session limits and context carry |
| 38 | `ff1ee2b6f87d39acac0a56292215fc5239be9a91` | `18e4bc4c40448105a8af0f97fc4041f6b11d8b61` | Phase 2.5 Step 3: clarification state machine for fra chat |
| 39 | `ae0a9ded795d86f8b10da0c5dd08236b7fb36c07` | `9bb8727565a5e8e1e2d08b133f5ae508be18d015` | Phase 2.5 Step 4a: offline infrastructure for the live chat evaluation |
| 40 | `42077d4a5d9b9a5c891036fc8d5f43c918824eb9` | `879f4a710479b7ea4ccc09061df48b3cddb8842b` | Phase 2.5 Step 4b: live chat evaluation results |
| 41 | `c3a41c929e418d3d835a1f96b829b6a3375553f1` | `0dde743af39427de7b50da812a6b82d3ac9a8d56` | Phase 2.5 Step 5: documentation closure |
| 42 | `157dc8a59724efd8953156651b298f0c4595363c` | `3bbc3eb254d165a27466f852a4d207cae48c29bc` | Phase 2.5 Step 5: correct live versus offline transition coverage |
| 43 | `a20ac1ad8a2131a4a7980661d40879f31b59fb4b` | `fadcc70f29c1d47a0b8118be313a36932cf133af` | docs: close Phase 2.5 post-merge status |
| 44 | `9747d6128cc6fb20d5037f548bbae356dc115728` | `9af2d6e27a24773146edd17ed36a5397c6e96a1d` | docs: Milestone V S0 - README rewrite and public-readiness review |
| 45 | `1b4f29e238fc317490dbec434f983522c6450f9d` | `f29361a77af5cb46a2e9da0af2ff49f2ce0104d9` | ci: Milestone V S1 - minimal offline test workflow |
| 46 | `284abeff840056b59be2d61e68dd8a8a01d50753` | `2243a2a867ad30d1df4e683b9d7bb4f27f8756eb` | ci: remove lower-case proxy variables rejected as duplicates |
| 47 | `2a4c438c55075a698253aa10a8232db8d87da56a` | `97bad380304bc4174078779c554d86de9f33f4c8` | ci: fetch full history so the frozen case-file test can read 83e0332 |
| 48 | `192b2355e29686d3c8a46a559a94b5eadb4ff3cf` | `66f01b12ef7f0c636d1bb7a8ea6a84b99a94cb82` | docs: record verified S1 CI results |
| 49 | `a1da969682fc3600c23a29f8808d10f1f435d473` | `aa86682dd011cb767f10f1d39170adceb9a39a9d` | docs: record S1 CI verified green on master |
| 50 | `f7d2a8fb7a3e50212d9d6a142a86d3bca54c1b4c` | `4b090646b8c4bbf3a2352abc61854347de99c608` | evals: add offline reliability profile script |
| 51 | `b99548b183cda64f86ac938226906de5e2f82a71` | `68a0e98cf55329be910d36d75624b122e29b8f47` | docs: add reliability profile from 184 recorded runs |
| 52 | `635aa5425ba91f5950c4fde4d319164f281132cd` | `b0a4b4bdd9543e4d759c8e878deb744c56dd4be1` | docs: record S2 WS1 and open finding S2-F1 in PROGRESS |
| 53 | `8707478b9e88f282a858794049426b965db19720` | `d570897765ea15d94e9e8c7a394977cf6d5bc964` | examples: add five recorded runs copied from runs/ |
| 54 | `f0def0db7506fef5faa6ab57681faf6581993913` | `b8076f043a40e590efca16e35c9fb7ef3808f8f6` | examples: add printed trace timelines |
| 55 | `a6b12398a73a900c7dd0e9dc6a1c28737b7efcea` | `0fba520c00132ded270677e06ae00e0d7df3e3cb` | examples: add notes, index, provenance, offline demo and consistency tests |
| 56 | `50f1d53e2cccde0f5f638a8358a23d392d793637` | `234bcdd17b886c41771ba84aa40dcb252c50152d` | docs: link examples from README, correct the test count; record S2 WS2 and WS1 CI in PROGRESS |
| 57 | `54d93bfb99985169316e46e2ba1b4fca27840007` | `0d9552e922201a77283f621454232d2fe34eb748` | docs: record S2 WS2 done and master CI in PROGRESS |
| 58 | `1d57d391d1729242f102ab19442f8802a8c62349` | `d02d9f7027d9481fc003400c5d066c71e4a8a089` | tests: cover HTTP timeout, network-error, Retry-After date and invalid-JSON paths |
| 59 | `93934bd08b64e5678ba04d264ecfb07bdef1eafd` | `4763bf4d9e69c4badbde4b2279a9768e98fe317b` | tests: cover malformed companyfacts and fiscal-year matching |
| 60 | `62d7671854619e684c680ba0388fa9a9d6de0a25` | `11deee5b9915b276fc75464f54b0744e61682bd3` | tests: cover an unknown source cited in the summary |
| 61 | `ac6bd7da2c69e2081d3398c8e665fc0f28ec75df` | `53a85f0e192e320c7ecc9031eb1dd51bd76cb7e6` | tests: cover configuration error messages |
| 62 | `0702b7478212d35c4a1c2bd42f11e2a9b5fa6307` | `a9875de6e4bbd3590bec7278a8e15c5631007609` | docs: record S2 WS3 targeted tests in PROGRESS |
| 63 | `4fbdd9dd5efb71fcc11b004033551da83b91ad9f` | `ff147de0d3f6fb975cf334b90d7295ec691580bf` | docs: mark S2 WS3 targeted tests done in PROGRESS |
| 64 | `e18f540fb9aaa9e44e931c9be00cb83ff55f1d47` | `53bdfc3167a1f402f0a31eed73a802d885b37d09` | docs: correct S2 scope completion status |
| 65 | `1781875aa06d9d0382ceda2e1a6428c4e5b869c0` | `021e023cbe86640a6990ea4076a70a6d240e5e08` | docs: make project state and approvals survive context compaction |
| 66 | `971cd63d65fa0ef5c3df6e04389f8ee9484cbf52` | `64875bbfa4b49999d81e3c1f9840f4bdc5c79587` | docs: record S3 planning decisions; D12 approved but not active |
| 67 | `552740c575fc4be4826a95a18e19e8fa732ec388` | `8072eb97962bfa891765554b6fb8fb1b0d23f56b` | docs: record approval of J10 and D12-A1 B.2 |
| 68 | `bc247b553560563a4f89bcf5437c06635caca87d` | `d42efe89618d33c96c12068fd0ae8cb606783fc9` | docs: record owner approval of S3 pre-WS1 decisions K-0 to K-5 |
| 69 | `5eb59592c8f497372f1f46849fb5c1a10aeea25c` | `21266dbfab148d5316659e5831ba4e5d4c05f4dc` | docs: S3 pilot definition |
| 70 | `1da87f6b15dc08e3c7ec20fb1003085cb1e98074` | `3396a90bb00abd1d9becd0ee1ac27830774b446e` | evals/tests: machine-readable S3 pilot definition and offline check |
| 71 | `5058a6133c42924bf3295bc85fd12234054436cc` | `80730fa95ebbf46ee888ffb42aa01aa3a14117b3` | docs: record WS1 freeze |
| 72 | `c1106716d6d758f7d80a1aa84549e203ec741638` | `43246da65b8da877a6b913e8b4124d963cbbc88b` | evals/docs: revise definition-v1 FY0 filing source before first push |
| 73 | `67751ae61be962ae45d8af9e5b6aba32f72ed897` | `1d71558bfe944e66addf1e30ee53c2e23353adae` | docs: correct S3 pilot approval chronology |
| 74 | `07c1f941f80b2a2f5a3a8b6cc62ffedb14aebc32` | `8c7de2022ea70d21840a663785322618fda2feab` | docs: record S3 WS1 integration |
| 75 | `018ceba8298da44f59fa1d14015fa0cc9b38fd94` | `b794f2ea7ef1951b286958d82b3ce4ad19628b17` | build: add Fernet sealing dependency for S3 |
| 76 | `fab36f0c094ea5f1922c167c4f5f43124e008b09` | `2d7b6393cb6cc3503f3be27d0ff84266ae07e005` | docs: record S3 sealing dependency integration |
| 77 | `ba472346ff30f874cdc83d5338ae5b7ec013d0e5` | `bea157e0367486c694f18426dddc6ad1abf38ac9` | evals/tests: sealed S3 collection tool and offline tests (WS2) |
| 78 | `4fa7008b349e66ea59f730e8e3cdc94563a36418` | `3541f510e9be451540f1a6ef8d7a026df9a4d66c` | docs: S3 collection runbook, WS2 record and learning note 30 |
| 79 | `70ec862fdc77bb6af07a33bf1d7b0940b7823c99` | `1e1497546556c3f1bd313922da90c7d5af9573b5` | docs: record WS2 CI runs and update CLAUDE.md status |
| 80 | `6f9a414d270513f748075fc861474494bf0a2c0b` | `acbe9af80437d6b55e6438bbab6af9fe6c1fc597` | docs: record S3 scope reduction |
| 81 | `f8d194a85001e480e5dc413384977a0192ee7f4f` | `4aa7a3dd1b30d39618c9cb1b97f3ae8cb932d2c0` | evals/tests: S3 offline scoring script and synthetic tests (WS4a) |
| 82 | `10576a247b5ca01abfd924b522d61d2fa680bac4` | `a4f3079109d40ef10074fb92c7214b8ea5725f9b` | docs: S3 scoring runbook, WS4a record and learning note 31 |
| 83 | `7d7a471b35ae7f88b42e7712ab5bf5b640500562` | `0d6c8c9dd2397032b70397472cdbd0498df9a256` | evals/tests: X5 counts only annual-length duration facts (S-3) |
| 84 | `bc3f8dd09c2e776cd9d615347f364cfd6f6d9f89` | `745240e672fa5802a04048645506d5e4bc589d61` | docs: S3 scoring readings accepted, with rationale and tests |
| 85 | `2a25b9753d89a9a8c23cc12b193c6274deb4c7a1` | `3f0b20708d96924cdb3bec29e133760f3b8b09a4` | docs: record S3 D7a owner decisions (run not yet authorised) |
| 86 | `d990add35024cca424ea08ba3bf29db65c809f44` | `c9f7829b79422697f800504c1673f8e2d7f1f0aa` | docs: record S3 D7a pre-run clock check, run and verification |
| 87 | `cf1adfeb1a98fe07a91cb4ed3055af14b5fcf94d` | `954105e15cc4e9ff12b01a91341cb8e81c30a551` | evals: S3 D7a sealed evidence d7a-20261125T130252Z |
| 88 | `4e91ec6882da27a6c0ed1f7ca3fb27230e96cf60` | `5bf08e90bfac706e51d6a32df359aca6c69db730` | docs: update CLAUDE.md current state after S3 D7a |
| 89 | `faf986b00225c8edbdad106d98887073d9866882` | `2a96f290a8eba867d67e56d724e2bd4c342be3d0` | docs: record S3 D12 activation preparation (D12 still inactive) |
| 90 | `1197aa73b051b9b7106d8b15a3d45cbf7e594188` | `44d55d6d2f9a33952427473323383301e9d20354` | docs: S3 D7a learning note and ground-truth UTF-8/LF rule |
| 91 | `12ec0d5799b80f7c6f14be8dd02cd8f2073ee556` | `eae5718bc6d41b5bc0b910ad0e8a433be33f8029` | docs: record S3 D12 recording decisions and status (D12 still inactive) |
| 92 | `4685151dbab143c1b8ae22c186cf8c1acd329d63` | `030e331bf0572cfc3f4e71b96a42c324622bf07b` | docs: add S3 D12 collection guide (D12 still inactive) |
| 93 | `8bce5c816e2e9473b4d53df78b99fd6249f825f7` | `534a260dc93775368f781cb010b480274a1eea30` | docs: record S3 D12 activation (2026-11-30, expiry 2027-01-14) |
| 94 | `9d77b4a1cbfe33d84a46c2222f584f641ded8088` | `5306c399fe6620e145cfae71daaa3e9fd5958ac7` | docs: update CLAUDE.md D12 status to active |
| 95 | `11bc659629aee7a4452566272c323199c76f1cb9` | `aadd938df21b27a267e89cb45a23a4eb13434625` | docs: record S3 D12 ground-truth status and owner review (no figures) |
| 96 | `170cc918cf352e92388e9766dcc4e0a51a6d6ef6` | `10406c456fc7550024cbfeb0c377381294e5516e` | docs: record S3 D12 completion, DEV-Q3 deviation and DIM-LIM limitation (no figures) |
| 97 | `a0b508fd0df1b312d23c6082ab6cde7dc88d4b3c` | `5a511bd6b0e1ff31fcd14738805514228a1aed8b` | docs: final project status; S3 collected, not scored (no figures) |
| 98 | `b3b8c5211e143c9a6e4851f8e4cb27ce2136b4ff` | `b73e425071b3574094348c352523da3823d1ea7c` | docs: clarify validation and data limitations |
| 99 | `9d0b288ac21b3c92c82a63c745a4a21e45f55968` | `23e4aaa5877aa023962dad76ec78063bfcc63459` | docs: record final audit and project closure |
