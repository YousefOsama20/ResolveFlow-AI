# Dataset registry

Download dates and file digests below describe the local acquisition. The checksum lock also includes all optional Electronics shards.

## Tau?-Bench Retail

Revision `65e418bb7cea9cbf546811ac9ec96e7f4468e6c4`. [Official source](https://github.com/sierra-research/tau2-bench).

Operational retail fixtures and private benchmark evaluation. 500 customers, 1,000 orders, 50 products, 591 variants and 114 tasks. Text retail files are pinned. Voice-specific fixtures are outside this phase.

MIT from the pinned repository. Commercial use and redistribution are permitted under MIT with the copyright and permission notice carried forward. The local acquisition includes LICENSE.

| File | Download date | Bytes | SHA-256 |
| --- | --- | ---: | --- |
| `LICENSE` | 2026-12-07 | 1,072 | `e67c5aa0074dfcaefd3c3a1aedb94cb539234aecd15d5a972574e3200e6252fe` |
| `db.json` | 2026-12-07 | 2,811,616 | `413a65160adbdb5fde0ffc0015c49b6d70250b10c18128de169b597af7766765` |
| `tasks.json` | 2026-12-07 | 345,982 | `8e03ebce7901bd6218e7a7dc3105faa9324091a68058f7fe61c65262868812e8` |
| `split_tasks.json` | 2026-12-07 | 3,263 | `ed0580ec52575b63fbf76568af42490da6ee7783ecb4aa81af46961291358f20` |
| `policy.md` | 2026-12-07 | 6,699 | `2c9652afbce57d6e087768d37cda64d31c53d50b3e3225cfdb791bac66466467` |
| `reference/data_model.py` | 2026-12-07 | 8,799 | `f5ad09590953855cc49d2ab2ad5c0594be408cae74d1500fb278e5a6bf2c50d6` |
| `reference/tools.py` | 2026-12-07 | 31,325 | `d0a9afdd44dbb1e7b1b4d19e0acf8ba9e3c99db78f775383a4b63fe5b0ccf52a` |
| `reference/environment.py` | 2026-12-07 | 1,884 | `f7fd25aedcef80d0652320d082670d87ea046d0ddc511535d1c4015bd4d52537` |
| `reference/utils.py` | 2026-12-07 | 248 | `a385b085b63d0e5921c15f7e2201b00df1d984990f4dbb7b24a867e3bf7cb648` |
| `reference/evaluator.py` | 2026-12-07 | 15,060 | `adc929736ee3d75186fcd5c7cf5d5a4036814a9b73a845f7a513b39a44e9bc93` |
| `reference/evaluator_env.py` | 2026-12-07 | 12,038 | `e883703cb57120ac193af7b6cf2c7e1d1394db80591600824275a54ec0114989` |
| `reference/evaluator_action.py` | 2026-12-07 | 8,150 | `4347ec90fd09db73b9f7e46515220363f91f0c3b12aeddf7ece83346f49227f8` |

## Bitext Retail E-commerce

Revision `12dd624ddcd3057382b2faad661bcda1fa869491`. [Official source](https://huggingface.co/datasets/bitext/Bitext-retail-ecommerce-llm-chatbot-training-dataset).

English inquiry understanding data only. 44,884 CSV rows, 46 intents and 13 categories. Authored benchmark inquiries and responses include placeholders and source style tags.

CDLA-Sharing-1.0 allows commercial use. Publication of source or enhanced data carries CDLA terms, attribution and applicable change notices. The processed inquiry splits retain source content. [License text](https://cdla.dev/sharing-1-0/).

| File | Download date | Bytes | SHA-256 |
| --- | --- | ---: | --- |
| `bitext-retail-ecommerce-llm-chatbot-training-dataset.csv` | 2026-12-07 | 42,624,013 | `13a988266fed4e2b2c1ff947a89ef220ce09b5b13ac83c4a1496c0d7b81e8127` |
| `README.md` | 2026-12-07 | 10,100 | `7d86648704deb3cbe9171a0d0596ca8030e999691f9f05346038c80e699f17d0` |

## Amazon Reviews 2023 Electronics metadata

Revision `2b6d039ed471f2ba5fd2acb718bf33b0a7e5598e`. [Official source](https://huggingface.co/datasets/McAuley-Lab/Amazon-Reviews-2023).

Independent catalog. The first source shard has 161,002 records. The default pipeline imported the first 10,000 unique parent ASINs in source order, a deterministic convenience sample. Ten shard SHA-256 values are pinned. The first sample has no verified currency metadata.

The official dataset card and project documentation publish no explicit dataset license. Commercial and redistribution rights remain unverified, including rights in listing text and images. Treat this acquisition as a local research catalog until rights are confirmed. [Project documentation](https://amazon-reviews-2023.github.io/).

| File | Download date | Bytes | SHA-256 |
| --- | --- | ---: | --- |
| `README.md` | 2026-12-07 | 30,343 | `98564a55cfca48704ee5c9d30df11f5a0c24d00e19c53c4ec7fb34abcec5ae0f` |
| `full-00000-of-00010.parquet` | 2026-12-07 | 219,918,692 | `116fe3967889da3d2fd1f5785f46532955d7c952649aa8eebf6eb6434bb9db16` |
