# Poodle's Plate — дневник питания

Личный дневник питания: пишешь свободным текстом «2 яйца и 150 г творога 5%»,
DeepSeek оценивает граммы и КБЖУ, ты правишь и подтверждаешь, а дашборд
показывает, сколько осталось на день.

Монолит на Python + SQLite: один процесс, один файл БД, без Docker, Redis,
сборки фронтенда и SPA. Интерфейс на русском (по умолчанию) и английском,
даты — `28.11.2026`, время — 24 часа `08:30`.

---

## Что внутри

```
app/            FastAPI: main, config, db, auth, calc, formats, i18n,
                deepseek, day (сборка сводки дня), routes_pages/api/admin
templates/      Jinja2-шаблоны страниц и карточек
static/         app.css, app.js, theme.js, иконки Lucide, иконка приложения (SVG/PNG), шрифт Inter
locales/        ru.json и en.json — все тексты интерфейса
migrations/     нумерованные SQL-миграции (версия в PRAGMA user_version)
tests/          pytest: расчёты, форматы, разбор DeepSeek, паритет словарей
deploy/         systemd-юнит, Caddyfile, скрипт бэкапа
scripts/        create_admin.py — первый администратор
schema.sql      копия схемы для быстрого просмотра
```

Стек: Python 3, FastAPI, Uvicorn (1 воркер), Jinja2, SQLite (`sqlite3`, WAL),
`httpx`, `bcrypt`, `python-dotenv`, pytest. Фронтенд — HTML + один CSS + два
небольших JS-файла, без npm.

---

## Локальный запуск

Нужен Python 3.12+ (проверено на 3.15).

```bash
cd poodleplate

python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt

cp .env.example .env               # Windows: copy .env.example .env
```

В `.env` для локальной разработки обязательно поставьте:

```
COOKIE_SECURE=false
DATA_DIR=./data
SECRET_KEY=любая-длинная-случайная-строка
```

Создайте первого администратора:

```bash
python scripts/create_admin.py
# или без вопросов:
python scripts/create_admin.py --login oleg --name "Oleg" --password "poodle123"
```

Запустите приложение:

```bash
uvicorn app.main:app --reload --port 8000
```

Откройте <http://127.0.0.1:8000> — попадёте на `/login`.
Без `DEEPSEEK_API_KEY` всё работает, кроме кнопки «Распознать»: приём пищи
можно вводить вручную.

Проверить тесты:

```bash
pytest
```

Быстрый запуск на Windows без активации venv:

```powershell
$env:PYTHONPATH="."
.\.venv\Scripts\python.exe -m uvicorn app.main:app --port 8000
```

---

## Переменные `.env`

| Переменная | Зачем |
| --- | --- |
| `SECRET_KEY` | секрет приложения; сгенерируйте `python -c "import secrets; print(secrets.token_urlsafe(48))"` |
| `DEEPSEEK_API_KEY` | ключ DeepSeek, только на сервере |
| `DEEPSEEK_BASE_URL` | по умолчанию `https://api.deepseek.com` |
| `DEEPSEEK_MODEL` | имя быстрой текстовой модели без размышлений; **проверяйте на [странице моделей](https://api-docs.deepseek.com/quick_start/pricing) при деплое** |
| `DEEPSEEK_VISION_MODEL` | мультимодальная модель для фото (`deepseek-flash`) |
| `DEEPSEEK_TIMEOUT` | таймаут запроса, секунды (30) |
| `DOMAIN` | домен для Caddy и проверки Origin |
| `TZ_DEFAULT` | часовой пояс новых пользователей (`Europe/Moscow`) |
| `DATA_DIR` | папка с файлом БД (по умолчанию `data/`) |
| `COOKIE_SECURE` | `true` на HTTPS-сервере, `false` на локальном http |
| `LOG_LEVEL` | `INFO`, `DEBUG` и т.п. |

Секреты не попадают в браузер, в `request_json` и в логи.

---

## Деплой на Ubuntu 26.04 (VPS 1 ГБ RAM)

Все команды выполняются по порядку от пользователя с `sudo`.

### 1. Пользователь и каталоги

```bash
sudo useradd --system --create-home --home-dir /opt/poodleplate --shell /usr/sbin/nologin poodle
sudo mkdir -p /opt/poodleplate/data
sudo chown -R poodle:poodle /opt/poodleplate
```

Скопируйте проект в `/opt/poodleplate` (git clone или scp), сохранив владельца
`poodle`.

### 2. Пакеты и виртуальное окружение

```bash
sudo apt update
sudo apt install -y python3-venv sqlite3 caddy ufw
sudo -u poodle python3 -m venv /opt/poodleplate/.venv
sudo -u poodle /opt/poodleplate/.venv/bin/pip install -r /opt/poodleplate/requirements.txt
```

### 3. Конфиг

```bash
sudo -u poodle cp /opt/poodleplate/.env.example /opt/poodleplate/.env
sudo -u poodle nano /opt/poodleplate/.env
sudo chmod 600 /opt/poodleplate/.env
```

Заполните `SECRET_KEY`, `DEEPSEEK_API_KEY`, `DEEPSEEK_MODEL`, `DOMAIN`,
`TZ_DEFAULT`. `COOKIE_SECURE` оставьте `true`.

### 4. Первый администратор

```bash
cd /opt/poodleplate
sudo -u poodle .venv/bin/python scripts/create_admin.py
```

Дальше всех пользователей заводит админ в `/admin`.

### 5. systemd

```bash
sudo cp /opt/poodleplate/deploy/poodleplate.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now poodleplate
sudo systemctl status poodleplate --no-pager
```

Приложение слушает только `127.0.0.1:8000`, миграции применяются при старте.

### 6. Caddy и HTTPS

```bash
sudo nano /opt/poodleplate/deploy/Caddyfile   # замените example.com на домен
sudo cp /opt/poodleplate/deploy/Caddyfile /etc/caddy/Caddyfile
sudo systemctl restart caddy
```

Caddy сам выпустит сертификат Let's Encrypt после того, как DNS домена
указывает на сервер. Статика отдаётся напрямую с `Cache-Control: immutable`.

### 7. Файрвол и swap

```bash
sudo ufw allow OpenSSH
sudo ufw allow 80
sudo ufw allow 443
sudo ufw enable

sudo fallocate -l 1G /swapfile
sudo chmod 600 /swapfile
sudo mkswap /swapfile
sudo swapon /swapfile
echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab
```

### 8. Ночной бэкап

```bash
sudo -u poodle mkdir -p /opt/poodleplate/backups
sudo chmod +x /opt/poodleplate/deploy/backup.sh
sudo -u poodle crontab -e
```

Добавьте строку (каждую ночь в 03:30):

```
30 3 * * * /opt/poodleplate/deploy/backup.sh >> /opt/poodleplate/backups/backup.log 2>&1
```

Скрипт делает `sqlite3 .backup`, сжимает gzip и хранит 14 последних копий
в `/opt/poodleplate/backups`. Проверить:

```bash
sudo -u poodle /opt/poodleplate/deploy/backup.sh
ls -lh /opt/poodleplate/backups
```

Скачать копию на свой компьютер:

```bash
scp poodle@example.com:/opt/poodleplate/backups/poodleplate-*.db.gz .
```

Восстановление:

```bash
sudo systemctl stop poodleplate
gunzip -c poodleplate-2026-11-28T033000Z.db.gz | sudo -u poodle tee /opt/poodleplate/data/poodleplate.db > /dev/null
sudo rm -f /opt/poodleplate/data/poodleplate.db-wal /opt/poodleplate/data/poodleplate.db-shm
sudo chown poodle:poodle /opt/poodleplate/data/poodleplate.db
sudo systemctl start poodleplate
```

### 9. Обновление

```bash
cd /opt/poodleplate
sudo -u poodle git pull
sudo -u poodle .venv/bin/pip install -r requirements.txt
sudo systemctl restart poodleplate
```

Миграции применятся при старте. Логи: `sudo journalctl -u poodleplate -f`.
Память: `systemctl status poodleplate` (строки Memory) или `systemd-cgtop`.

---

## Как пользоваться

- **Главный экран** `/day/28.11.2026`: кольцо калорий, остаток, макросы,
  приёмы пищи, вес, вода, план и шаги. Приёмы сгруппированы по типу
  (завтрак / обед / ужин / перекус), тип явно показан на каждой карточке.
  Стрелки листают дни, клик по дате открывает календарь (ввод `ДД.ММ.ГГГГ`);
  клик по дню сразу переходит на него, кнопка «Сегодня» возвращает
  к текущему дню.
- **Приём пищи**: кнопка «Приём пищи» → текст или фото → «Распознать» (DeepSeek)
  → проверка и правка таблицы → «Сохранить». Можно «Ввести вручную».
  Правка граммов пропорционально пересчитывает КБЖУ строки; прямая правка
  КБЖУ отключает автопересчёт. Фото сжимается в браузере до 1400 px JPEG,
  уходит в DeepSeek как base64 и сохраняется в записи приёма (BLOB)
  вместе с распознанным текстом и продуктами; в раскрытом приёме видно
  превью, по клику открывается полное фото.
- **Вода и шаги** обновляются оптимистично: число меняется сразу, при ошибке
  откатывается с тостом.
- **Вес и замеры**: одна запись на день, повторная перезаписывает. Кнопка под
  карточкой открывает график за 30 дней.
- **Дашборд в чат** копирует текстовую сводку дня в буфер обмена.
- **Профиль**: язык (RU/EN), пол, дата рождения, рост, веса, дата цели,
  активность (с раскрывающейся таблицей уровней и коэффициентов КФА),
  часовой пояс (со смещением от UTC), стакан, цели воды и шагов,
  цели КБЖУ: цель дневника (похудение / поддержание / набор мышечной массы),
  BMR и TDEE только для справки, редактируемые целевая калорийность
  и дефицит/профицит 10–20 %. БЖУ всегда рассчитывается автоматически
  от целевой калорийности (поля только для чтения), «Рассчитать автоматически»
  считает калорийность и раскладывает БЖУ, смена пароля.
  Под белками, жирами и углеводами показываются граммы, ккал (4/9/4)
  и процент от целевой калорийности. Поля целей КБЖУ пустые, пока их
  не рассчитали; в ккал допустимо любое положительное число. Двойной клик
  по полю даты открывает календарь с выбором месяца и года, затем дня.
  Под целями — раскрывающееся пояснение к целевой калорийности.
  Кнопка «Сохранить профиль» продублирована вверху страницы, рядом
  с «Дашборд», — на мобильных не нужно листать до конца формы.
- **Тема**: светлая по умолчанию, тёмная включается кнопкой в шапке;
  выбор сохраняется в профиле и в браузере.
- **PWA**: манифест и иконки 192/512 + maskable, apple-touch 180;
  на домашний экран ставится оригинальная иконка проекта — белый пудель
  в кремовой миске с монограммой PP на розовом фоне. Та же иконка стоит
  в шапке приложения и на экране входа.
- **Админка** `/admin`: отдельная панель, дашборд администратору недоступен.
  Пользователи (создать, сбросить пароль: подтверждение → окно с новым паролем
  и кнопкой копирования, включить/выключить, удалить с подтверждением паролем
  администратора), сортировка по клику на заголовки и фильтры по логину, имени,
  роли, статусу и дате создания, журнал DeepSeek (последние 50 запросов,
  фильтр ошибок), размер БД, свободное место, скачивание бэкапа, выход.
  В колонке «Создан» — дата и время в часовом поясе админа.

---

## Как считается

Все формулы — в `app/calc.py`, каждая покрыта тестом:

- BMR по Миффлину — Сан Жеору, TDEE = BMR × коэффициент активности.
- Целевая калорийность: для похудения TDEE минус дефицит 10–20 %, для
  поддержания равна TDEE, для набора массы TDEE плюс профицит 10–20 %.
- БЖУ всегда считается от целевой калорийности: белки — по максимуму
  диапазона цели, жиры — по минимуму, углеводы — остаток до 100 %.
  Получается 35/25/40 % для похудения, 30/25/45 % для поддержания и
  35/20/45 % для набора; граммы — по формулам ккал/%/4 (жиры /9),
  с округлением до целого грамма.
- «День» считается в часовом поясе из профиля; в БД даты — ISO, в интерфейсе —
  только `ДД.ММ.ГГГГ` и `ЧЧ:ММ`.

---

## DeepSeek

- Запрос: `POST {DEEPSEEK_BASE_URL}/chat/completions`, JSON-режим,
  `temperature 0.2`, `max_tokens 1500`, таймаут 30 с.
- С фото запрос идёт в `DEEPSEEK_VISION_MODEL` (`deepseek-flash`): content
  состоит из текстового блока и `image_url` с base64 data URL. Форматы:
  JPEG/PNG/WebP/GIF; на клиенте фото сжимается, сервер принимает до 5 МБ
  и тело запроса до 8 МБ.
- Одна повторная попытка при таймауте, 429 или 5xx (пауза 2 с).
- 401/402 → «Проблема с ключом или балансом DeepSeek».
- Лимит: 30 запросов на пользователя в час.
- Каждый вызов, включая ошибочный, пишется в `ai_requests` вместе с сырым
  ответом; base64-изображение в лог не попадает (заменяется на `[image]`).
  В админке это видно. Записи старше 180 дней удаляются автоматически.
- Пока пользователь не нажал «Сохранить», в `meals` ничего не пишется.

Имя модели не захардкожено: при деплое сверьте его со
[страницей моделей](https://api-docs.deepseek.com/quick_start/pricing) и
задайте в `.env` (`DEEPSEEK_MODEL`). Нужна быстрая модель без режима
размышлений — она выбирается именно именем модели, без нестандартных
параметров запроса (подробнее в `DECISIONS.md`).

---

## Тесты

```bash
pytest
```

Покрыто: формулы (`test_calc.py`), форматы дат/времени/чисел
(`test_formats.py`), разбор ответа DeepSeek — валидный JSON, markdown-обёртка,
пустые items, мусор, отрицательные числа, превышения лимитов
(`test_deepseek_parse.py`), паритет `ru.json`/`en.json` (`test_i18n.py`).

---

## Частые вопросы

**Не приходит письмо/нет HTTPS.** Caddy выпускает сертификат только при
доступном домене и открытых портах 80/443; проверьте
`sudo journalctl -u caddy -n 50`.

**DeepSeek отвечает 400.** Скорее всего, изменилось имя модели — обновите
`DEEPSEEK_MODEL` в `.env` и перезапустите сервис.

**Время в приложении сдвинуто.** Проверьте `TZ_DEFAULT` и часовой пояс
в профиле пользователя.

**Логин не работает после перезапуска.** Сессии хранятся в БД, перезапуск их
не сбрасывает; если пользователь деактивирован — сессии удаляются.

**Нужно сбросить пароль без входа.** Админ может сбросить пароль в `/admin`
(кнопка «Сбросить пароль» покажет новый). Если админ один и пароль утерян —
временно создайте нового: `python scripts/create_admin.py --login admin2 ...`.

**Хочу проверить потребление памяти.** `systemctl status poodleplate` —
строка Memory; целевой уровень — до 150 МБ, в юните стоит `MemoryMax=300M`.

---

## Безопасность

- Пароли — bcrypt, сессии — случайный токен в БД и HttpOnly-cookie
  (Secure, SameSite=Lax, 30 дней с продлением при активности).
- CSRF: для всех POST/PUT/DELETE обязательны `X-Requested-With: fetch` и
  совпадающий Origin.
- После 5 неудачных входов с одного IP — пауза 15 минут.
- Все SQL-запросы параметризованы, Jinja2 экранирует вывод, `raw_response`
  в админке показывается только как текст.
- Тело запроса ограничено 64 КБ (для `/api/meals*` с фото — 8 МБ),
  текст приёма — 500 символов.
- CSP, HSTS, nosniff и Referrer-Policy выставляет Caddy; инлайн-стилей и
  инлайн-скриптов в разметке нет.
