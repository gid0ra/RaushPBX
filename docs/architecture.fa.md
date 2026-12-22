<div dir="rtl">

# معماری RaushPBX

[English](architecture.md) · **فارسی**

وضعیت نسخه **v0.3.0**.

## کانتینرها

همه کانتینرها در پروژه Compose به نام `rpbx` هستند و از شبکه میزبان استفاده می‌کنند. همه چیز جز SIP و RTP فقط روی `127.0.0.1` گوش می‌دهد.

</div>

```text
 phones (LAN) ── SIP 5060/udp, RTP 10000-10999/udp ──► rpbx_asterisk
                                                          ▲   ▲
 browser ── SSH tunnel ──► rpbx_web (nginx, 127.0.0.1:8480)    │   │ ARI 8482 (reload, info)
                             │ /api                       │   │ AMI 8483 (contacts)
                             ▼                            │   │
                           rpbx_api (FastAPI, 127.0.0.1:8481) ┘
                             │            │       writes generated config ──► /etc/asterisk/rpbx (read-only in Asterisk)
                             ▼            ▼
                 rpbx_db (PostgreSQL, 5482)  rpbx_redis (6382)
                             ▲
 rpbx_asterisk ── call records (cdr_pgsql, role rpbx_cdr: insert only) ┘
```

<div dir="rtl">

| کانتینر | کار |
|---|---|
| `rpbx_asterisk` | Asterisk 24.0.0 ساخته‌شده از کد منبع. PJSIP روی UDP 5060، RTP روی 10000 تا 10999، پذیرش فقط از `RPBX_LAN_CIDR` و سرویس‌دهنده‌های ترانک. گزارش تماس را در `rpbx_db` می‌نویسد. ARI روی 8482 و AMI روی 8483، هر دو فقط داخل سرور |
| `rpbx_api` | REST API زیر `/api` (مستندات OpenAPI در `/api/docs`). کاربران، نشست‌ها، داخلی‌ها، CSV، تنظیمات Asterisk، وضعیت. ابزار خط فرمان `rpbx-admin` |
| `rpbx_db` | PostgreSQL: کاربران، داخلی‌ها (رمزهای SIP رمزنگاری‌شده)، ترانک‌ها (رمزها رمزنگاری‌شده)، مسیرها، تنظیمات تماس، گزارش تماس، گزارش رویدادها. برای هر اتصال TCP، حتی از loopback، رمز لازم است (`deploy/postgres/pg_hba.conf`) |
| `rpbx_redis` | نشست‌ها، محدودیت تلاش ورود، قفل‌ها، حافظه کوتاه‌مدت وضعیت |
| `rpbx_web` | nginx بدون دسترسی root که پنل React را می‌دهد و `/api` را به `rpbx_api` می‌فرستد؛ با CSP سخت‌گیرانه و سرآیندهای امنیتی |

## تنظیمات Asterisk

- فایل‌های ثابت در `asterisk/config/` بخشی از ایمیج هستند. فایل‌های دارای رمز (`pjsip.conf`، `ari.conf`، `manager.conf`) هنگام شروع کانتینر از `*.tmpl` با `envsubst` و فهرست مشخص متغیرها ساخته می‌شوند تا `${...}` در dialplan دست نخورد.
- داخلی‌ها، ترانک‌ها، مسیرها و تنظیمات تماس در دیتابیس هستند. با هر تغییر، `rpbx_api`:
  1. فایل‌های `pjsip_rpbx.conf` و `extensions_rpbx.conf` را از قالب‌های Jinja2 می‌سازد (همه مقادیر دوباره بررسی می‌شوند)،
  2. آن‌ها را به‌صورت اتمی در پوشه تولیدی می‌نویسد (دسترسی 0640، نسخه قبلی به‌صورت `.bak`، و نشانگر `.unverified` تا تأیید)،
  3. ماژول‌های `res_pjsip.so`، `res_pjsip_outbound_registration.so` و `pbx_config.so` را از راه ARI دوباره بارگذاری می‌کند،
  4. همه endpointها (داخلی‌ها و `trunk-<id>`) را از راه ARI بررسی می‌کند و اگر Asterisk هم‌نظر نباشد فایل‌های قبلی را برمی‌گرداند.
- تغییرها ۲ ثانیه جمع می‌شوند؛ قفل Redis جلوی دو اعمال هم‌زمان را می‌گیرد؛ اعمال ناموفق در پس‌زمینه با فاصله افزایشی دوباره امتحان می‌شود. API هنگام شروع هم یک بار اعمال می‌کند.
- پوشه تولیدی مال `2001:2000` با دسترسی `2750` است: API (uid 2001) می‌نویسد، Asterisk (gid 2000) می‌خواند، و هیچ کس دیگر دسترسی ندارد.

## تماس‌ها

</div>

```text
 phone ──► [internal] ──► extension? ──► ring it
                │
                └──► [rpbx-outbound]: first route whose pattern matches
                        ├─ number cleaned to digits * # +, checked for length (fails closed)
                        ├─ category (emergency, local, mobile, national, international) vs. the extension's permission
                        ├─ limits: per trunk and in total, counted on the trunk call (emergency is exempt)
                        └─ Dial trunk 1 ─(down / refused / full)─► trunk 2 ─► …

 provider ──► [from-trunk] (only trunk endpoints, matched by provider address)
                └──► number called (request URI, or To header) ──► [rpbx-inbound] route ──► extension
                                                                       └── no route ──► default (1001) or refuse
```

<div dir="rtl">

- تماس خروجی: شماره فقط به رقم و `* # +` پاک می‌شود و طولش بررسی می‌شود (اگر درست نباشد رد می‌شود). دسته شماره (اضطراری، شهری، موبایل، بین‌شهری، بین‌الملل) با مجوز داخلی مقایسه می‌شود. سقف هر ترانک و سقف کل روی خود تماس ترانک شمرده می‌شود (اضطراری معاف است). اگر ترانک اول قطع، ردکننده یا پر باشد، ترانک بعدی امتحان می‌شود.
- تماس ورودی: فقط endpointهای ترانک (شناخته‌شده با آدرس سرویس‌دهنده) به `[from-trunk]` می‌رسند. شماره گرفته‌شده از request URI یا سرآیند To خوانده می‌شود و به مسیر ورودی، داخلی پیش‌فرض (۱۰۰۱) یا رد می‌رسد.
- ترانک ثبت‌نامی یک ثبت‌نام خروجی دارد که نام بخش احراز هویتش شامل هش نام کاربری و رمز است؛ پس با تغییر رمز، ثبت‌نام دوباره انجام می‌شود. آدرس IPv4 سرویس‌دهنده (برای نام دامنه، بعد از تبدیل به IP) به ACL پروتکل SIP اضافه می‌شود.
- انتقال تماس گوشی‌ها به `[rpbx-transfer]` می‌رود که فقط داخلی‌ها را دارد، پس با انتقال نمی‌شود مجوز را دور زد.
- وضعیت ترانک از AMI می‌آید: `PJSIPShowRegistrationsOutbound` برای ترانک ثبت‌نامی و نتیجه qualify برای ترانک IP.
- `tests/trunksim` یک Asterisk کوچک دوم است که تست دود و سرور توسعه از آن به‌عنوان سرویس‌دهنده آزمایشی استفاده می‌کنند (پروفایل Compose به نام `test`).

## گزارش تماس

- ماژول `cdr_pgsql` در Asterisk برای هر جفت طرف تماس یک سطر در جدول `cdr` می‌نویسد. این کار را با نقش `rpbx_cdr` انجام می‌دهد که فقط اجازه افزودن دارد. تماس‌های بی‌پاسخ، اشغال، ناموفق و ردشده هم ثبت می‌شوند. زمان‌ها UTC هستند.
- dialplan این فیلدها را اضافه می‌کند: `rpbx_direction`، `rpbx_from`، `rpbx_to`، `rpbx_extension`، `rpbx_trunk`، و `rpbx_result` برای تماس‌هایی که خود RaushPBX رد کرده است (denied، limit، no-route، invalid، failed).
- یک تماس می‌تواند چند سطر داشته باشد: یکی برای هر ترانک امتحان‌شده، یا بعد از انتقال. این سطرها `linkedid` یکسان دارند. API هر تماس را یک ردیف نشان می‌دهد: سطر پاسخ‌داده با طولانی‌ترین مکالمه، وگرنه آخرین سطر.
- `rpbx_api` هنگام شروع، رمز `rpbx_cdr` را از `RPBX_CDR_DB_PASSWORD` تنظیم می‌کند. به جای خود رمز، verifier از نوع SCRAM می‌فرستد. بعد `cdr_pgsql` را از طریق ARI بیرون می‌آورد و دوباره بارگذاری می‌کند، چون این ماژول ستون‌های جدول را فقط هنگام اتصال در زمان بارگذاری می‌خواند.
- API سطرهای قدیمی‌تر از مدت نگهداری (`cdr.retention_days`، پیش‌فرض ۳۶۵ روز) را کمی بعد از شروع و سپس روزی یک بار پاک می‌کند.

## NAT

آدرس عمومی‌ای که در پنل وارد می‌شود، به‌صورت `external_media_address` و `external_signaling_address` به transport پروتکل UDP اضافه می‌شود. `local_net` شبکه داخلی و loopback است. transport گزینه `allow_reload = yes` را دارد، پس با یک بارگذاری دوباره `res_pjsip` و بدون راه‌اندازی دوباره اعمال می‌شود.

## امنیت

- رمز کاربران پنل هش می‌شود؛ نشست‌ها توکن تصادفی در Redis هستند و با کوکی `HttpOnly` و `SameSite=Strict` فرستاده می‌شوند. تلاش ورود برای هر کاربر و هر نشانی محدود است.
- نقش‌ها: `admin` همه کار می‌کند؛ `operator` فقط می‌بیند و هرگز رمز SIP نمی‌بیند. API این را در هر درخواست بررسی می‌کند؛ پنل فقط چیزهایی را که نقش اجازه ندارد پنهان می‌کند.
- رمزهای SIP با Fernet و کلید `RPBX_SECRET_KEY` رمزنگاری می‌شوند. نمایش رمز، تعویض رمز، خروجی با رمز، ورودها و تغییرات در گزارش رویدادها ثبت می‌شوند.
- همه رمزها در `.env` هستند (خارج از Git، دسترسی 600) و با `deploy/gen-secrets.sh` ساخته می‌شوند.
- PostgreSQL برای هر اتصال TCP رمز می‌خواهد، حتی از برنامه‌های روی خود سرور: با شبکه میزبان، loopback بین همه برنامه‌های سرور مشترک است. نقش دیتابیس Asterisk فقط می‌تواند گزارش تماس اضافه کند.

## رابط کاربری

React، Vite، TypeScript، Tailwind CSS، TanStack Query، React Router و i18next. ترجمه‌ها در `frontend/locales/{en,fa}.json` با کلیدهای مستقل از زبان هستند؛ فارسی صفحه را راست‌به‌چپ می‌کند. یک قاعده ESLint متن بدون کلید ترجمه را رد می‌کند و یک تست بررسی می‌کند که هر دو زبان کلیدهای یکسان دارند.

## تست و CI

GitHub Actions روی هر PR: بررسی اسکریپت‌ها و Compose، برابری کلیدهای ترجمه، Ruff و pytest با PostgreSQL و Redis واقعی، ساخت Asterisk با تست دود (راه‌اندازی، dialplan، ARI و AMI فقط داخل سرور، بارگذاری دوباره تنظیمات)، و بررسی کد، تست و ساخت ایمیج رابط کاربری.

## خارج از v0.3.0

صف، منوی صوتی، ضبط مکالمه و تنظیم خودکار گوشی‌ها. قوانین فایروال میزبان در `deploy/firewall/` آماده است ولی به‌طور پیش‌فرض نصب نمی‌شود. این قوانین شبکه داخلی و سرویس‌دهنده‌های ترانک را اجازه می‌دهند و آدرس سرویس‌دهنده‌ها هر ۵ دقیقه به‌روز می‌شود.

</div>
