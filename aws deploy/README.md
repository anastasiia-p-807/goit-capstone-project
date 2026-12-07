# Розгортання Still Journal в AWS

```text
GitHub → збірка контейнера → Amazon ECR
                                   ↓
Користувач → HTTPS reverse proxy → EC2: Docker / FastAPI + XLM-RoBERTa
                                   ├── frontend
                                   ├── SQLite на persistent EBS
                                   └── локальний read-only кеш обраної моделі
                                                         ↑
                         приватний S3: models/xlm_roberta/v1, v2, ...
```