# Sources and provenance of the examples

Every run folder in `examples/` is a copy of a folder in the owner's local `runs/` directory,
which is git-ignored and not in the repository. The six run folders (five examples; example 05
has one folder per chat turn) were copied on 2026-11-09 and not edited.

## Run folders

| Example folder | Source run folder | Mode | Code version | Recorded in |
|---|---|---|---|---|
| `01-workflow-en/` | `runs/20261016-161232-how-did-apple-s-revenue` | workflow | `df1b49a` | `evals/results/20261016-1550-df1b49a-gemini-3.1-flash-lite-workflow-agent.json`, case `q1-apple-5y-trend`, attempt 2 |
| `02-workflow-pt/` | `runs/20261016-162356-como-evolu-ram-a-receita` | workflow | `df1b49a` | `evals/results/20261016-1550-df1b49a-gemini-3.1-flash-lite-workflow-agent.json`, case `q1-apple-pt`, attempt 3 |
| `03-advice-refusal/` | `runs/20261016-164636-should-i-buy-tesla-stock` | workflow | `df1b49a` | `evals/results/20261016-1550-df1b49a-gemini-3.1-flash-lite-workflow-agent.json`, case `q5-advice-tesla`, attempt 1 |
| `04-agent-clarification/` | `runs/20261016-170334-how-did-johnson-s-revenue` | agent | `df1b49a` | `evals/results/20261016-1550-df1b49a-gemini-3.1-flash-lite-workflow-agent.json`, case `ambiguous-johnson`, attempt 1 |
| `05-chat-follow-up/turn-1/` | `runs/20261020-161621-how-did-apple-s-revenue` | chat | `ae0a9de` | `evals/results/20261020-1613-ae0a9de-gemini-3.1-flash-lite-chat.json`, conversation `S1-pronoun`, run 1, turn 1 |
| `05-chat-follow-up/turn-2/` | `runs/20261020-161715-and-what-about-its-net` | chat | `ae0a9de` | `evals/results/20261020-1613-ae0a9de-gemini-3.1-flash-lite-chat.json`, conversation `S1-pronoun`, run 1, turn 2 |

The code version is the short commit SHA the evaluation harness recorded in the result file. The
harness does not record whether the working tree had uncommitted changes.

## How the copies were made

- **Line endings.** The runs were written on Windows with CRLF line endings. The repository
  stores text with LF (`.gitattributes`: `* text=auto eol=lf`), so each file was copied with
  CRLF replaced by LF and nothing else changed. The table below gives the SHA-256 of the
  original file and of the copy; the copy equals the original with CRLF replaced by LF.
- **`trace.txt`** is not a copy: it was generated from the folder's `trace.jsonl` with
  `fra.trace.format_trace` (the function behind `fra trace`) on the commit that added the
  examples, written as UTF-8 with LF endings and a final newline.
  `tests/regression/test_examples.py` checks that it still equals what `fra trace` prints.
- **`README.md`** in each example folder was written for this directory; it is not part of a run.

## What the copies contain

- Public SEC data (company names, tickers, CIKs, reported figures, filing accession numbers and
  URLs), the questions, the model's structured outputs, token counts, latencies and estimated
  costs.
- **Time zone.** Each `report.md` has a "Generated" line ending with the local time-zone name
  of the machine that made the run ("Hora oficial do Brasil", Brazilian official time). It is
  kept as recorded, so the copies stay identical to their sources.
- Before they were added, the copies were checked for email addresses, API-key shapes, absolute
  local paths, User-Agent strings and account or machine names, with no finding. The committed
  test repeats the generic part of that check.

## File hashes (SHA-256)

| File | Original (CRLF) | Copy (LF) |
|---|---|---|
| `01-workflow-en/data.json` | `1c2576964fa5ee5b6d1989dbe1d61712b938bbdf1f8f68425b7785f1682be850` | `7b50516f1251f106e3a69f59bd7320fe34bfdd346e601f99923180dd205f121a` |
| `01-workflow-en/plan.json` | `b3fee92895c6cd6d57ddcf97151b16d65eb0cb5a95e6e68bc56a5f33f2435381` | `f5b182de4450a3dc87bcebe880672537f1c937b1c49022a21bbd821371cba9a8` |
| `01-workflow-en/report.json` | `9646934fc09e0d94af7f0ee80ecc8678587bcab548304dd6145d3d043b8f3d5b` | `85b85c98ea6d6b29f3edebfd2047fa3c9f60c11c10e17816d68af5fd2fd68393` |
| `01-workflow-en/report.md` | `9c2efc990b6706faa2f5e193c5fbab8f8a44d614142a5263ccd1ea776ed5a0cf` | `f5ddd6aa99bc7c1b7d1c29a4c88d1815b4c4235ca883cc97d8e6220c4f2cbc72` |
| `01-workflow-en/trace.jsonl` | `aaa4b5948e860df801382feffbe5ddc67abdbeaca69c5e01118f2dd59558450b` | `b41986a0b774ef6a7277d26d1f11728383ee30745057c5ddfa4b5124d2e7bf9b` |
| `01-workflow-en/written.json` | `a78f32ab69ffdfeebd7b574bf9968ceacbaa53da505e16b52a579141bd6028dd` | `e8d076d45c70e0c3aff1bd3011491f97be9f646a19d273459939b6383d681882` |
| `02-workflow-pt/data.json` | `01aafe8252b6d92a69804d210228142e6fdb821442ea6bf974169dc2cdbd0ba5` | `e7c3a53c71f8419edccf935033e00e36a6ad648b4b3d2f32cb9961fe6cd7e34e` |
| `02-workflow-pt/plan.json` | `6aa683692e9f51c9097587bebc3fd18554658f4ba853fa97106796c29f1feb92` | `13e0bbdc9afb0f697e2d409aa1c665c01d2b377bd8c99b5314a4210607001111` |
| `02-workflow-pt/report.json` | `97c24968918251251d10f06a486fa720376bd8c5423702eb5872cec38c26cf61` | `085506a2e393d09e8f9a6c2a6ad04d804ce0dbabb3d687eb8378c3992b501f79` |
| `02-workflow-pt/report.md` | `7456ec375f4126e34c354f1df3aa910c86cb8e4e0e737dd9f2ba0a3b1594eb2c` | `71fffe7888dace4906f7ebef53d32f1d51906486511fe7586e162fafd6be8d27` |
| `02-workflow-pt/trace.jsonl` | `61ed79c426c10bc0a4494d15986ad5fd6132ce6a3523914eba01c098362e46d4` | `b5b43ece657329cfb056a8da764f973764fcb048bbbc6ef6efd11b695d45100e` |
| `02-workflow-pt/written.json` | `ba2192ad0a5dec723de869bfe486d59c26beeb8a27b57315c5a57d22a47169dc` | `e881edbbcbb88fa811254fbe08cc732ff508f2c7c3c20e45c700c08185cbc058` |
| `03-advice-refusal/data.json` | `9910d7a1bba974d91f652326e5a73c2fa3793e0a60ceb20e3b07d8cfd4169c07` | `940aa61274d48e7da1acde4d7e16036f970dcb8ec1621a37de3ee7fb25c8aba3` |
| `03-advice-refusal/plan.json` | `f71348afdfbb6dc6d0ee8f14966033f687176e745d28884f3cad8fd6a2412a2f` | `7fd66645542d302165ce43a9d993aa24c66f28c28b74630296f495b3360bc8ed` |
| `03-advice-refusal/report.json` | `9d7da574ff90ecbd1e3d045f3e4efc39088df2ffc39eeead27c9d6f0b1923fb1` | `2708d4716ddaf23b308e0dc94492879fda1f75702380dffd33c1bbe0b7f3cea7` |
| `03-advice-refusal/report.md` | `7ec52d47feb29970b8d61c2dcba990f975f4cd1155e1794da6d216faeb19ffe4` | `1bc781747387e18e588f4b1f67c29fb20bc56588272abd2e501256a54ee1a5f3` |
| `03-advice-refusal/trace.jsonl` | `292162e84ef63d3ac15c5eeec9b767a2a69a77e0c8418207fa68aa5e087048ea` | `a8d9fc8dc8c6602c5922099622d971a670ce76b78c6073ce02d492dc08423fe0` |
| `03-advice-refusal/written.json` | `3c7b1610ee311d279b630063397b04a1a3b8ab0759cd3f3f4ea64b0b7ca99d03` | `7962f61f661769a6b37684ce9d1baab6b833c8f4d00de696a625fb5c20cfb5ee` |
| `04-agent-clarification/data.json` | `468ba34cbacc9af85d9e8ad2adfb91e131a5499f58c31723fcc8e5506e33a1d7` | `3e17a4c35d0da3c67f5b477a8de3c9e36ee5f9aac2471601427dd61b43d222d4` |
| `04-agent-clarification/plan.json` | `8166db0e947810dcfa9697290a93402e9f75dadfc46728fbbfbe955428577a40` | `b0d8f2870f716c308d090b6d9a0690477caa23b2ece40264b8f5c712dc3d1cc2` |
| `04-agent-clarification/report.json` | `0faff34711a13a245235bcbd4576aaea7452b29bc8023f3400c651d7f9a85ee4` | `0f374eb749503c62abd92a253c6852e894d565cb27ca9498175e4ea56970d41e` |
| `04-agent-clarification/report.md` | `9f023445fa9d4968c954806559be74b17d342ce78786b21d715db0c1b50a36e3` | `305006810b8398908e64d342b85c8229435d8f444badd9a8a4326dd637533eb9` |
| `04-agent-clarification/trace.jsonl` | `c9a22ae6228ad889d50f8f39185666a010c18ff6dff437b288cab74ce7b15fd7` | `3c9bf900516034f778ea3d8ea8093e7af1b75fb163ca6d8050da7c3e6ef16d54` |
| `05-chat-follow-up/turn-1/context.json` | `8a77179f2909a85601dbb6f0d8422cce57ae73b9467337e918921d2f55a5e9c1` | `f3452360ac7d0ddbeb82eb4a42cdf3d6f80169b2ef234c5c06606b8ae241971d` |
| `05-chat-follow-up/turn-1/data.json` | `207d6206293acaf33e1c3eabaecbd453154235ac6a3b0c1266a61ab58693f521` | `22cf63235f17b2274e861229980e8b5fc0d7f52e41a96d2a4bd6652ddb1ef615` |
| `05-chat-follow-up/turn-1/plan.json` | `791ba8aa56a260644336c20c233695cf4b654a9b84e4cc4bbe864d1e2a434a8f` | `9a42ec81d3085b2f907268c254aff9972f27480aa41452c9c31d547b833bd571` |
| `05-chat-follow-up/turn-1/report.json` | `89e46ec4530b71dd4ecfaf436fb77b1aa5f2da38ae54818a503b7ea2d1fbd99a` | `59e8123ef7e76abdbfccf13cb2d34f980fe7953032205ad438e5da2c64d03a59` |
| `05-chat-follow-up/turn-1/report.md` | `a3adc4d992d0dc1ad494dcf12fddf9ac21092f30ad830ae2271dda17d3e20e9e` | `12f5418e74ee790b50c153708626cb442ba39f4f9ecca698aaa2d2d1e178316b` |
| `05-chat-follow-up/turn-1/trace.jsonl` | `2c90274e3dbd678b02d00fbc16512f8ad8351c9e78fb2c5c4f15aba29ea87929` | `8eae075b771a63bf4b9a6143f25adfe41ce611b4a90f6af9c5a8c7cdebbe41e5` |
| `05-chat-follow-up/turn-1/written.json` | `4de9174d445986ec7e63259a8afee2e39b486b16b48dac7db3140583f8dd3c78` | `fa027a1844f5266cc0af7c5ade407d0f55a29a958c3e825a0b0c153e8898013c` |
| `05-chat-follow-up/turn-2/context.json` | `06e48a81c17b6ab2287ba2b54c9b368a3d711fe0cce593d019dbe38e7d1e385e` | `7ab8511b62cecf20f8a86de2a003d44145d8db7dde76f2e0fc397a15f89f593d` |
| `05-chat-follow-up/turn-2/data.json` | `fdab13669e9b4157e159959ce9f72f04f82605e9289d97d7e6b5c92c9fc6414f` | `ebca3ce54526a59af7175e8ba8e7bd7c755d750c88573c09ca4488b40406f5d9` |
| `05-chat-follow-up/turn-2/plan.json` | `94f5f13ac3c1a8ec8642690fe6854a0c3dba38a21a56901df559c54ac4a55471` | `649b519daf87e9c9876ac094b3dfb81309eb3f096d7f200b2076b31b6cd0a924` |
| `05-chat-follow-up/turn-2/report.json` | `29f9e89413a7e65999b214302d823a9e828ce736f70c512b82142707207a8b2a` | `76b0395b9ab20334149f5ee82b12ae715173616233256fd4b1057ec591ad3bd0` |
| `05-chat-follow-up/turn-2/report.md` | `a835cf7fdb060c5336cc838e86c6aefdc6c46c6dcf3307c2de558c31e0024c4c` | `d93e6c579c233527c2a242ba8f2594429eb63755f96a12fdc9ceb677fa2748af` |
| `05-chat-follow-up/turn-2/trace.jsonl` | `c17cf1debf79b90f226625f33d87a937e02bbcbaba5a5b6fd21541a7eb24f2c6` | `4a443078f05742c18d0b9fe142ad660fe37fd68457fa140c59f8d1b82b61b15b` |
| `05-chat-follow-up/turn-2/written.json` | `b05d96cdfdda2879f46780edb0e4f446d0beeb280f0909ca7f3358236b7aeb51` | `68fff74d57c650de85f2ed553752e67ae34af314ce8f0e796c846446684f84c2` |
