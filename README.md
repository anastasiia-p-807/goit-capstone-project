# Still Journal

Локальний щоденник: React + FastAPI + SQLite та XLM-RoBERTa для 18 маркерів
у тексті

Поточна версія моделі - `v1`;
після нового clone ваги потрібно отримати окремо. Якщо модель недоступна,
щоденник і статистика настрою продовжують працювати.

- Backend на Python и FastAPI - backend/
- Інтерфейс на React і TypeScript - frontend/
- SQLite для літератури та щоденника - data/
- Україномовні тести для навчання — UA_data_set/
- Навчання моделей і графіки - Models/ukrainian-comparison/
- Модель (ваги, конфігурація та токенізатор) - StorageS3/
- AWS деплой через Terraform, EC2 і Docker Compose - deploy/aws/

## Результати на тестовій вибірці

- XLM-RoBERTa — macro-F1 0,9464, micro-F1 0,9456.
- Ukr-RoBERTa — macro-F1 0,9409, micro-F1 0,9408.
