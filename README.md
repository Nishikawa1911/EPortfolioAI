# EPortfolioAI

**Gemini жасанды интеллектін қолдану арқылы студенттердің электрондық портфолиосын автоматтандырылған талдау және бағалау ақпараттық жүйесі**

Колледж студенті жетістіктерін (сертификат, диплом, жоба, ғылыми жұмыс) жүктейді, жүйе құжатты талдап, балл есептейді, Gemini Document Validator құжаттың талаптарға сәйкестігін тексереді, оқытушы соңғы шешімді қабылдайды. Жүйеде өндірістік практиканың 12 құжатын (DOCX/PDF) толтыру, тексеруге жіберу және оқытушының қабылдауы бар.

![Студент панелі](docs/screenshots/02_student_kompyuter.jpg)

> **Маңызды.** Gemini Document Validator нәтижесі (`compliance_score`) — ресми баға емес, кеңес. Соңғы шешімді әрқашан оқытушы қабылдайды.

---

## Мазмұны

1. [Мүмкіндіктер](#мүмкіндіктер)
2. [Технологиялар](#технологиялар)
3. [Архитектура](#архитектура)
4. [Орнату](#орнату)
5. [Баптау (.env) және Gemini API кілті](#баптау-env-және-gemini-api-кілті)
6. [Дерекқор және іске қосу тәртібі](#дерекқор-және-іске-қосу-тәртібі)
7. [Рөлдер және демо-аккаунттар](#рөлдер-және-демо-аккаунттар)
8. [Өндіріске (production) шығару](#өндіріске-production-шығару)
9. [API](#api)
10. [Тестілеу](#тестілеу)
11. [Жоба құрылымы](#жоба-құрылымы)
12. [Белгілі шектеулер](#белгілі-шектеулер)

---

## Мүмкіндіктер

| Рөл | Не істей алады |
|---|---|
| **Студент** | Тіркелу/кіру; жетістік жүктеу (PDF, DOCX, TXT, сурет); AI балл және Gemini Validator нәтижесін көру; түзетуге қайтарылған құжатты ауыстыру; өндірістік практиканың 12 құжатын толтыру, алдын ала қарау, DOCX/ZIP/PDF жүктеу, тексеруге жіберу; практика күнделігі мен тапсырмалары |
| **Оқытушы** | Тек өзіне тағайындалған студенттерді көру; тексеру кезегі; құжатты мақұлдау / түзетуге қайтару / қабылдамау; Validator нәтижесімен келісу/келіспеу; практика құжаттарын қабылдау, күнделікті тексеру, тапсырма беру |
| **Әкімші** | Пайдаланушыларды қосу, рөл/пошта/құпиясөз өзгерту, бұғаттау; оқытушыға студент тағайындау; балл салмақтары, AI және Validator параметрлері (өзгеріс тарихымен); статистика; жүйе журналы |

Негізгі модульдер:

- **AI бағалаушы** (`app/services/ai_evaluator.py`) — Gemini болса, мәтінді Gemini талдайды; кілт жоқ немесе қате болса, TF-IDF негізіндегі резервтік талдау қолданылады. Балл = санат салмағы × деңгей коэффициенті × сапа + әртүрлілік бонусы.
- **Gemini Document Validator** (`app/services/document_validator.py`) — құжатты `config/document_requirements.json` талаптарымен салыстырады: табылған/жоқ бөлімдер, қателер, ұсыныстар, қысқаша қорытынды. Gemini әр табылған бөлімге құжаттан дәлел келтіреді, сервер оны құжат мәтінінен іздейді — табылмаса бөлім «жоқ» саналады (ойдан шығаруға қарсы қорғаныс).
- **Өндірістік практика** (`app/services/practice_*.py`, `static/index.html`) — 12 құжат браузерде Word шаблонынан жасалады; сервер бос өрістерді, студент деректерінің құжатта бар-жоғын және шаблонды тексереді; әр жіберу жеке нұсқа болып сақталады; қабылданған құжат бекітіледі; PDF LibreOffice арқылы.
- **Қауіпсіздік** — PBKDF2-HMAC-SHA256 (120 000 итерация), HS256 JWT, рөлдік рұқсат, құпиясөз ауысса ескі токен жарамсыз, кіруді бұзып-жаруға қарсы шектеу (15 минутта 5 қате → 429), қауіпсіздік HTTP тақырыптары (CSP, X-Frame-Options, nosniff), логта кілттер жасырылады, DOCX zip-бомбадан қорғау.

## Технологиялар

| Қабат | Технология |
|---|---|
| Backend | Python 3.10+ (3.9 минимум), FastAPI, Uvicorn, Pydantic 2 |
| Дерекқор | SQLite (стандартты `sqlite3`, бөлек сервер керек емес) |
| AI | Google Gemini (`google-genai`, әдепкі модель `gemini-2.5-flash`), резерв — TF-IDF |
| Мәтін алу | `pypdf` (PDF), `zipfile`+XML (DOCX), міндетті емес OCR: `pytesseract` + Tesseract |
| Frontend | Бір бет: `static/index.html` (HTML/CSS/JavaScript, JSZip), бейімделгіш дизайн |
| PDF экспорты | LibreOffice (`soffice`), міндетті емес |
| Тест | pytest, Playwright (міндетті емес), python-docx (міндетті емес) |

## Архитектура

```
Браузер (static/index.html: студент / оқытушы / әкімші беттері, 12 құжат генераторы)
   │  HTTPS, JSON, Authorization: Bearer <JWT>
   ▼
FastAPI (app/main.py)
   ├─ routers/      auth · portfolio · teacher · admin · report · practice · validator   (жұқа HTTP қабаты)
   ├─ deps.py       current_user, require_role (рөлдік рұқсат)
   ├─ services/     бизнес-логика: auth, portfolio, teacher, admin, access, practice_*, validation,
   │                ai_evaluator ──► Gemini API (кілт болса) / TF-IDF (резерв)
   │                document_validator ──► Gemini API / ережеге негізделген резерв
   └─ database.py   SQLite (data/eportfolio.db), схема v6, автоматты миграция
Файлдар: data/uploads/ (жетістіктер), data/practice_docs/ (практика құжаттарының нұсқалары), data/logs/
```

Сызба: `docs/diagrams/architecture.png`, ER: `docs/diagrams/er_diagram.png`. Толығырақ: `docs/DEFENSE.md` (архитектура, ER диаграммасы, API, демонстрация сценарийі).

## Орнату

Талап: **Python 3.10+** (3.9 та жұмыс істейді), интернет (бірінші орнату үшін). PDF экспорты керек болса — LibreOffice.

```bash
git clone https://github.com/<сіздің-аккаунт>/EPortfolioAI.git
cd EPortfolioAI

python -m venv .venv
# Windows:  .venv\Scripts\activate
# Linux/macOS:
source .venv/bin/activate

pip install -r requirements.txt
cp .env.example .env          # Windows: copy .env.example .env
```

Іске қосу (кез келгені):

```bash
python -m uvicorn main:app --port 8000        # қолмен
python start.py                               # бос порт тауып, браузерді өзі ашады
./run.sh                                      # Linux/macOS
run.bat                                       # Windows (екі рет басу)
```

Браузерде: <http://127.0.0.1:8000>. Swagger (тек development): <http://127.0.0.1:8000/docs>.

Visual Studio: `EPortfolioAI.sln` ашып, F5 (`start.py`). VS Code: `.vscode/launch.json` → «E-Portfolio AI (F5)».

Міндетті емес қосымшалар:

```bash
pip install -r requirements-ocr.txt          # суреттен мәтін (OCR) + Tesseract бағдарламасы
# PDF: Linux — sudo apt install libreoffice-writer;  Windows — libreoffice.org-тан орнату
```

## Баптау (.env) және Gemini API кілті

Барлық баптау `.env` файлында (ол `.gitignore` арқылы GitHub-қа **жіберілмейді**). Үлгі — `.env.example`.

| Айнымалы | Мәні | Әдепкі |
|---|---|---|
| `GEMINI_API_KEY` | Gemini кілті. Бос болса, жүйе резервтік талдаумен жұмыс істейді | бос |
| `GEMINI_MODEL` | Gemini моделі | `gemini-2.5-flash` |
| `EPORTFOLIO_ENV` | `development` немесе `production` | `development` |
| `EPORTFOLIO_SECRET` | JWT құпия кілті; production-да **міндетті**, кемінде 32 таңба | бос → `data/secret.key` өзі жасалады |
| `EPORTFOLIO_DATA_DIR` | дерекқор, файлдар, логтар қалтасы | `./data` |
| `EPORTFOLIO_SEED_DEMO` | `1/0` — демо-аккаунттар | dev-те `1`, prod-та `0` |
| `EPORTFOLIO_ENABLE_DOCS` | `1/0` — Swagger | dev-те `1`, prod-та `0` |
| `EPORTFOLIO_TOKEN_TTL_HOURS` | токен мерзімі (сағат) | `12` |
| `EPORTFOLIO_SOFFICE` | LibreOffice жолы (PATH-та болмаса) | бос |
| `EPORTFOLIO_VALIDATE_ON_UPLOAD` | жүктегенде Validator-ды автоматты іске қосу | `1` |
| `EPORTFOLIO_VALIDATOR_MAX_RUNS` | студенттің қайта тексеру шегі | `5` |

Басымдық: нақты орта айнымалысы > `.env` > әдепкі мән.

### Gemini API кілтін енгізу

1. <https://aistudio.google.com/apikey> бетіне Google аккаунтымен кіріп, **Create API key** басыңыз.
2. `.env` файлын ашып, жолды өзгертіңіз:
   ```env
   GEMINI_API_KEY=сіздің_кілтіңіз
   ```
   (`.env.example`-дегі `your_gemini_api_key_here` үлгісі өзгертілмей қалса, кілт жоқ деп саналады.)
3. Серверді қайта іске қосыңыз.
4. Тексеру: әкімші ретінде кіріп, бағалау параметрлері бетінде «Gemini: кілт бапталған ✅» жазуын көріңіз (кілттің өзі ешқашан көрсетілмейді). Жаңа жетістік жүктегенде Validator нәтижесінде «⚠️ жеңілдетілген» белгісі болмауы керек — ол болса, Gemini шақыруы сәтсіз болған (себебі `data/logs/app.log`-та).

Кілтті ешқашан кодқа, `.env.example`-ге немесе GitHub-қа жазбаңыз. Кілт байқаусызда жарияланса — AI Studio-да оны дереу өшіріп, жаңасын жасаңыз.

## Дерекқор және іске қосу тәртібі

SQLite қолданылады, бөлек дерекқор серверін орнату **керек емес**. Сервер іске қосылғанда `init_db()` келесі ретпен орындалады:

1. `data/`, `data/uploads/`, `data/practice_docs/` қалталары жасалады.
2. Ескі 1-нұсқа файлдары (`eportfolio.db`, `uploads/` түбірде) болса, `data/` бос кезде көшіріледі (түпнұсқа өзгермейді).
3. 14 кесте `CREATE TABLE IF NOT EXISTS` арқылы жасалады; жетіспейтін бағандар қосылады; индекстер жасалады.
4. Әдепкі балл салмақтары жазылады (бұрын жоқ болса).
5. Дерекқор бос болса және демо рұқсат етілсе — 3 демо-аккаунт жасалады.
6. Ескі нұсқадан көтерілгенде деректерді толықтыру (v4: оқытушыға студент тағайындау, v5: ресми баллды бекіту).
7. `PRAGMA user_version = 6`.

Миграция тек қосады (жаңа кесте/баған), бар деректерді өшірмейді. Сақтық көшірме: сервер тоқтап тұрғанда `data/` қалтасын толық көшіру жеткілікті.

Дерекқорды нөлден бастау: серверді тоқтатып, `data/` қалтасын өшіріп (немесе атын өзгертіп), қайта іске қосыңыз.

## Рөлдер және демо-аккаунттар

Демо-аккаунттар **тек development** режимінде және дерекқор бос болғанда жасалады:

| Рөл | Пошта | Құпиясөз |
|---|---|---|
| Әкімші | `admin@aogu.kz` | `admin123` |
| Оқытушы | `teacher@aogu.kz` | `teacher123` |
| Студент | `student@aogu.kz` | `student123` |

Бұл құпиясөздер тек жергілікті сынаққа арналған. Жария серверде демо-аккаунттарды қолданбаңыз.

Жаңа тіркелген студент әкімші оны оқытушыға тағайындағанша ешбір оқытушыға көрінбейді.

## Өндіріске (production) шығару

```bash
# .env
EPORTFOLIO_ENV=production
EPORTFOLIO_SECRET=<python -c "import secrets;print(secrets.token_hex(32))" нәтижесі>
GEMINI_API_KEY=<кілт>

# бірінші әкімшіні қосу (құпиясөз жасырын сұралады, кемінде 8 таңба)
python -m app.create_admin --email admin@college.kz --name "Әкімші"

# сервер
python -m uvicorn main:app --host 0.0.0.0 --port 8000
```

Тексеру тізімі:

- [ ] `EPORTFOLIO_ENV=production` (Swagger мен демо-аккаунттар өшеді);
- [ ] `EPORTFOLIO_SECRET` ≥ 32 таңба (әйтпесе сервер іске қосылмайды);
- [ ] HTTPS (nginx/Caddy кері прокси арқылы);
- [ ] `data/` сақталатын дискіде және тұрақты сақтық көшірмесі бар;
- [ ] бір uvicorn процесі (кіру шектеуі жадта сақталады, бірнеше процесте ортақ емес).

### Render.com-ға орнату (интернетте ашылатын сілтеме)

Репозиторийде `render.yaml` (Render Blueprint) және `deploy/render_start.sh` бар.

1. <https://render.com> сайтына GitHub аккаунтымен кіріңіз.
2. **New → Blueprint** басып, `EPortfolioAI` репозиторийін таңдаңыз.
3. Render үш мәнді сұрайды (бұл мәндер GitHub-қа түспейді):
   - `GEMINI_API_KEY` — Gemini API кілті;
   - `EPORTFOLIO_ADMIN_EMAIL` — бірінші әкімшінің поштасы;
   - `EPORTFOLIO_ADMIN_PASSWORD` — әкімші құпиясөзі (кемінде 8 таңба).
   `EPORTFOLIO_SECRET` кілтін Render өзі жасайды.
4. **Apply** басыңыз. Орнату біткен соң сайт `https://eportfolioai.onrender.com` (немесе Render берген басқа) сілтемесінде ашылады.

Тегін тариф шектеулері:

- дискі тұрақты емес — сервер қайта іске қосылғанда дерекқор мен жүктелген файлдар өшеді (әкімші орта айнымалыларынан қайта қосылады); тұрақты жұмыс үшін ақылы тарифте **Disk** қосып, `EPORTFOLIO_DATA_DIR` айнымалысын соған бағыттаңыз;
- 15 минут әрекетсіздіктен кейін сервер ұйықтайды, келесі ашылу ~1 минут күтеді;
- LibreOffice орнатылмаған, сондықтан практика құжаттарын PDF-ке экспорттау қолжетімсіз (DOCX жұмыс істейді).

## API

Барлығы 43 маршрут. Авторизация: `Authorization: Bearer <token>` (`/api/auth/*` қоспағанда).

| Топ | Әдіс және жол | Рөл |
|---|---|---|
| Auth | `POST /api/auth/register`, `POST /api/auth/login`, `GET /api/me` | барлығы |
| Портфолио | `POST /api/portfolio/upload`, `GET /api/portfolio/{id}/file`, `POST /api/portfolio/{id}/resubmit` | студент (файлды оқытушы/әкімші де) |
| Validator | `GET /api/portfolio/{id}/validation`, `POST /api/portfolio/{id}/validation/run`, `POST /api/teacher/portfolio/{id}/validation/review`, `GET /api/validator/requirements` | студент / оқытушы |
| Оқытушы | `GET /api/teacher/students`, `GET /api/teacher/student/{id}`, `POST /api/teacher/portfolio/{id}/review`, `GET /api/teacher/overview`, `GET /api/teacher/queue` | оқытушы, әкімші |
| Практика | `GET /api/practice/me`, `POST /api/practice/profile`, `POST /api/practice/diary`, `POST /api/practice/doc-status`, `GET /api/teacher/practice/{student_id}` | студент / оқытушы |
| Практика құжаттары | `POST /api/practice/docs/{n}/file`, `GET /api/practice/docs/{n}/file`, `GET /api/practice/docs/{n}/pdf`, `GET /api/practice/docs/{n}/versions` | студент / оқытушы |
| Тапсырмалар | `GET /api/practice/tasks`, `POST /api/practice/tasks`, `PUT /api/practice/tasks/{id}`, `DELETE /api/practice/tasks/{id}` | студент / оқытушы |
| Есеп | `GET /api/report/{student_id}` | студент (өзі), оқытушы, әкімші |
| Әкімші | `GET/PUT /api/admin/weights`, `GET/POST /api/admin/users`, `PUT /api/admin/users/{id}`, `GET/PUT /api/admin/teachers/{id}/students`, `GET /api/admin/stats`, `GET /api/admin/logs`, `GET/PUT /api/admin/ai-settings`, `GET /api/admin/settings/history`, `GET/PUT /api/admin/system-params` | әкімші |

## Тестілеу

```bash
pip install -r requirements-dev.txt
python -m pytest -q
```

Қосымша (міндетті емес) тесттер — 12 практика құжаты мен интерфейс (браузер):

```bash
pip install playwright python-docx
python -m playwright install chromium
# PDF тесттері үшін LibreOffice керек
```

Кесте түріндегі есеп (тест атауы / күтілетін / нақты / PASS-FAIL):

```bash
EPORTFOLIO_TEST_REPORT=report.json python -m pytest tests/test_stage8_*.py
```

Тесттер уақытша қалтада жұмыс істейді (`tmp_path`), нақты `data/` дерекқорына тимейді. Нәтижелер есебі: `docs/TEST_REPORT.md`.

## Жоба құрылымы

```
EPortfolioAI/
├── main.py                 `uvicorn main:app` үшін кіру нүктесі
├── start.py, run.sh, run.bat   іске қосу скрипттері
├── app/
│   ├── main.py             қолданба фабрикасы (роутерлер, қате өңдеу, қауіпсіздік тақырыптары, статика)
│   ├── config.py           .env және баптаулар
│   ├── database.py         SQLite схемасы, миграция, демо-деректер
│   ├── security.py         құпиясөз хэші, JWT
│   ├── deps.py             current_user, require_role
│   ├── create_admin.py     бірінші әкімшіні қосу (production)
│   ├── routers/            HTTP маршруттары (7 файл)
│   └── services/           бизнес-логика (12 файл)
├── config/document_requirements.json   Validator талаптары (кодсыз өзгертіледі)
├── static/index.html       бүкіл интерфейс
├── tests/                  pytest тесттері (тест деректері тек осында)
├── docs/                   DEFENSE.md, TEST_REPORT.md, CHANGELOG.md, DECISIONS.md, reports/, screenshots/
├── requirements*.txt, .env.example, pytest.ini
└── EPortfolioAI.sln/.pyproj, .vscode/   IDE файлдары
```

## Белгілі шектеулер

- CSP `'unsafe-inline'` рұқсат етеді, себебі бүкіл интерфейс бір HTML файлдағы inline скрипт.
- Токен браузердің `localStorage`-інде сақталады.
- Кіру шектеуі (brute-force) процесс жадында — бірнеше worker-де ортақ емес.
- Gemini жауабының сапасы модельге тәуелді; сондықтан Validator нәтижесі тек кеңес, шешімді оқытушы қабылдайды.
- PDF экспорты LibreOffice орнатылған серверде ғана жұмыс істейді (Word нұсқасы әрқашан қолжетімді).
