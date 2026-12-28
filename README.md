# **¿ локи | предложка бот**

<p align="center">
  <img src="banner.png" width="800" alt="баннер">
</p>

Привет! Спасибо за поддержку нашего сообщества! Ниже приведена инструкция по настройке бота.

## ⚙️ Настройка

1. **Подготовьте необходимые данные:**
    * 🔑 **Токен бота** от [@BotFather](https://t.me/BotFather).
    * 🆔 **ID канала** (куда постить) и **ID чата модерации** (где админы жмут кнопки), а также **ID обсуждения канала** (сейчас не используется, может в будущем что-то придумаем!).
    * 👤 **ID главного админа** (`ADMIN_ID`, один) — полный доступ к боту и назначение админов.
    * 📂 **Путь к БД** (для Docker — `sqlite+aiosqlite:////data/bot_database.db`, для запуска без Docker — `sqlite+aiosqlite:///database/bot_database.db`).

2. **Конфигурация:**
    * Скопируйте файл `.env.example` в новый файл `.env`.
    * Заполните все поля своими данными.

3. **Запуск:**
    ```bash
    pip install -r requirements.txt
    python bot.py
    ```

### 🐳 Сборка образа

```bash
docker buildx build --builder multi --platform linux/amd64,linux/arm64 -t sakkkurai/sleepwalkeerrbot:X.Y.Z -t sakkkurai/sleepwalkeerrbot:latest --push .
```

Вместо `X.Y.Z` укажите версию из `config.py`, она же должна стоять в `docker-compose.yaml`. Если сборщика `multi` ещё нет, создайте его:

```bash
docker buildx create --name multi --driver docker-container
```

### Необязательные настройки в `.env`

| Переменная | По умолчанию | Что делает |
|---|---|---|
| `TIMEZONE` | `Europe/Kyiv` | Часовой пояс для расписания и дат |
| `POST_INTERVAL_MINUTES` | `60` | Интервал между постами из очереди |
| `BACKUP_HOUR` | `5` | Час ежедневного бэкапа базы в личку главному админу |

Чтобы бот считал реакции на посты, он должен быть администратором канала.
Миграции применяются сами при запуске, перед этим рядом с базой создаётся её копия.

## 📖 Команды

Все команды с примерами, кнопки под постами и права доступа описаны в [COMMANDS.md](COMMANDS.md).

## 🐛 Репорт багов
Нашли баг или есть предложение? Создавайте новую [ишую](https://github.com/wxrldpaw/sleepwalkeerrbot/issues)!
