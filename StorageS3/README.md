# Локальне сховище версій моделі

Локально виконує роль Amazon S3 сховища.

```text
StorageS3/
  README.md
  active.json                         # вибір для наступного запуску процесу
  models/xlm_roberta/
    v1/
      manifest.json                   # версія, походження, контракт, SHA-256
      checkpoint/                     # config, tokenizer, model.safetensors
    v2/                               # майбудні версії
```

