# 词舟开放词库来源

`open-lexicon.tsv` 包含两套独立的开放数据。项目原有教学词库见 `dictionary.tsv`。

| 方向 | 数据和署名 | 授权 |
| --- | --- | --- |
| 汉英 | CC-CEDICT 社区编者，由 MDBG 发布。基于 Paul Andrew Denisowski 1997、1998 年的 CEDICT。快照为 2026-11-27T09:10:36Z。 | [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/legalcode) |
| 英汉 | FreeDict+WikDict English–Chinese 2025.11.23，由 Karl Bartel 维护。数据来自 Wiktionary 编者，经 DBnary 和 WikDict 整理。 | [CC BY-SA 3.0](https://creativecommons.org/licenses/by-sa/3.0/legalcode) |

汉英处理包括简繁词头展开、同词头释义合并、去重与字段规范化。英汉处理包括提取 TEI 中的中文释义、同词头释义合并、去重与字段规范化。两套数据均转换为 TSV，并剔除已存在于教学词库的词头。派生记录分别沿用所在方向的授权。

- [CC-CEDICT 项目](https://cc-cedict.org/wiki/) · [MDBG 发布页](https://www.mdbg.net/chinese/dictionary?page=cc-cedict) · [上游下载](https://www.mdbg.net/chinese/export/cedict/cedict_1_0_ts_utf-8_mdbg.txt.gz)
- [FreeDict 发布页](https://freedict.org/downloads/) · [固定版本源码包](https://download.freedict.org/dictionaries/eng-zho/2025.11.23/freedict-eng-zho-2025.11.23.src.tar.xz) · [WikDict](https://www.wikdict.com/) · [Wiktionary](https://www.wiktionary.org/)

使用 `python3 data/build_open_lexicon.py cedict.txt.gz freedict-eng-zho.src.tar.xz` 从相应版本的原始档案生成 TSV。
