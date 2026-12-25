<div dir="rtl">

# معماری RaushPBX

[English](architecture.md) · **فارسی**

وضعیت نسخه **v0.7.0**.

## کانتینرها

همه کانتینرها در پروژه Compose به نام `rpbx` هستند و از شبکه میزبان استفاده می‌کنند. همه چیز جز SIP، RTP و تنظیم خودکار گوشی‌ها (8485، فقط روی نشانی شبکه داخلی) فقط روی `127.0.0.1` گوش می‌دهد.

</div>

```text
 phones (LAN) ── SIP 5060/udp, RTP 10000-10999/udp ──► rpbx_asterisk
 phones (LAN) ── HTTP 8485 (settings files) ──► rpbx_prov ──► rpbx_db, rpbx_redis
                                                          ▲   ▲
 browser ── SSH tunnel ──► rpbx_web (nginx, 127.0.0.1:8480)    │   │ ARI 8482 (reload, info)
                             │ /api                       │   │ AMI 8483 (status, voicemail)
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
| `rpbx_prov` | تنظیم خودکار گوشی‌ها: HTTP ساده روی نشانی مرکز تلفن در شبکه داخلی، درگاه 8485؛ فایل تنظیمات گوشی‌های رومیزی و فایل یک‌بارمصرف نرم‌افزار تلفن؛ فقط شبکه داخلی؛ با ثبت در گزارش رویدادها |
| `rpbx_db` | PostgreSQL: کاربران، داخلی‌ها (رمزهای SIP رمزنگاری‌شده)، ترانک‌ها (رمزها رمزنگاری‌شده)، مسیرها، صداها، منوهای صوتی، ساعت کاری، گروه‌های زنگ، صف‌ها، رمزهای پیغام‌گیر (رمزنگاری‌شده)، گوشی‌ها (کد پیوند رمزنگاری‌شده)، تنظیمات تماس، گزارش تماس، گزارش رویدادها. برای هر اتصال TCP، حتی از loopback، رمز لازم است (`deploy/postgres/pg_hba.conf`) |
| `rpbx_redis` | نشست‌ها، محدودیت تلاش ورود، قفل‌ها، حافظه کوتاه‌مدت وضعیت |
| `rpbx_web` | nginx بدون دسترسی root که پنل React را می‌دهد و `/api` را به `rpbx_api` می‌فرستد؛ با CSP سخت‌گیرانه و سرآیندهای امنیتی |

## تنظیمات Asterisk

- فایل‌های ثابت در `asterisk/config/` بخشی از ایمیج هستند. فایل‌های دارای رمز (`pjsip.conf`، `ari.conf`، `manager.conf`) هنگام شروع کانتینر از `*.tmpl` با `envsubst` و فهرست مشخص متغیرها ساخته می‌شوند تا `${...}` در dialplan دست نخورد.
- داخلی‌ها، ترانک‌ها، مسیرها و تنظیمات تماس در دیتابیس هستند. با هر تغییر، `rpbx_api`:
  1. فایل‌های `pjsip_rpbx.conf`، `extensions_rpbx.conf`، `queues_rpbx.conf` و `voicemail_rpbx.conf` را از قالب‌های Jinja2 می‌سازد (همه مقادیر دوباره بررسی می‌شوند)،
  2. آن‌ها را به‌صورت اتمی در پوشه تولیدی می‌نویسد (دسترسی 0640، نسخه قبلی به‌صورت `.bak`، و نشانگر `.unverified` تا تأیید)،
  3. ماژول‌های `app_voicemail.so`، `res_pjsip.so`، `res_pjsip_outbound_registration.so`، `app_queue.so` و `pbx_config.so` را از راه ARI دوباره بارگذاری می‌کند،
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
                └──► number called (request URI, or To header) ──► [rpbx-inbound] route
                                     ├─ office hours? [rpbx-hours-<id>] ── closed ──► closed destination
                                     └─ destination: extension, voice menu [rpbx-ivr-<number>],
                                        ring group [rpbx-group-<number>], queue [rpbx-queue-<number>],
                                        voicemail [rpbx-voicemail] or hang up
                                     no route ──► default destination (extension 1001 at first)

 [rpbx-ivr-<number>]: Answer, Background(greeting), WaitExten
       key ──► any destination or repeat;  no valid key after the tries ──► fallback

 [rpbx-group-<number>]: Dial(all members, ring time)  or  Dial(member 1) ─► Dial(member 2) ─► …
       nobody answered ──► fallback
 [rpbx-queue-<number>]: Answer, Queue(rpbx-<number>, longest wait)
       TIMEOUT, FULL, JOINEMPTY, LEAVEEMPTY, JOINUNAVAIL, LEAVEUNAVAIL ──► fallback
```

<div dir="rtl">

- تماس خروجی: شماره فقط به رقم و `* # +` پاک می‌شود و طولش بررسی می‌شود (اگر درست نباشد رد می‌شود). دسته شماره (اضطراری، شهری، موبایل، بین‌شهری، بین‌الملل) با مجوز داخلی مقایسه می‌شود. سقف هر ترانک و سقف کل روی خود تماس ترانک شمرده می‌شود (اضطراری معاف است). اگر ترانک اول قطع، ردکننده یا پر باشد، ترانک بعدی امتحان می‌شود.
- تماس ورودی: فقط endpointهای ترانک (شناخته‌شده با آدرس سرویس‌دهنده) به `[from-trunk]` می‌رسند. شماره گرفته‌شده از request URI یا سرآیند To خوانده می‌شود و به مقصد مسیر ورودی (داخلی، منوی صوتی، گروه زنگ، صف یا قطع تماس) می‌رسد؛ اگر مسیر ساعت کاری داشته باشد، بیرون از آن به مقصد زمان تعطیل. شماره بدون مسیر به مقصد پیش‌فرض می‌رود (در ابتدا داخلی ۱۰۰۱).
- ترانک ثبت‌نامی یک ثبت‌نام خروجی دارد که نام بخش احراز هویتش شامل هش نام کاربری و رمز است؛ پس با تغییر رمز، ثبت‌نام دوباره انجام می‌شود. آدرس IPv4 سرویس‌دهنده (برای نام دامنه، بعد از تبدیل به IP) به ACL پروتکل SIP اضافه می‌شود.
- انتقال تماس گوشی‌ها به `[rpbx-transfer]` می‌رود که فقط داخلی‌ها را دارد، پس با انتقال نمی‌شود مجوز را دور زد.
- وضعیت ترانک از AMI می‌آید: `PJSIPShowRegistrationsOutbound` برای ترانک ثبت‌نامی و نتیجه qualify برای ترانک IP.
- `tests/trunksim` یک Asterisk کوچک دوم است که تست دود و سرور توسعه از آن به‌عنوان سرویس‌دهنده آزمایشی استفاده می‌کنند (پروفایل Compose به نام `test`).

## صداها، منوهای صوتی و ساعت کاری

- **صداها**: `rpbx_api` هر فایل بارگذاری‌شده را با `ffmpeg` (قالب‌های ورودی محدود، بررسی طول و حجم، سقف زمانی برای تبدیل) به WAV با ۸ و ۱۶ کیلوهرتز تبدیل می‌کند و با نام `sound-<id>.wav` و `.wav16` در `RPBX_DATA_DIR/asterisk/sounds` می‌نویسد. Asterisk این پوشه را فقط‌خواندنی دارد و `rpbx/sound-<id>` را پخش می‌کند. فایل‌ها یک‌جا جایگزین می‌شوند و شماره نسخه در API باعث می‌شود مرورگر صدای تازه را بگیرد.
- **ضبط با تلفن**: مدیر ضبط را برای یک صدا و یک داخلی به مدت ۱۰ دقیقه باز می‌کند. dialplan ساخته‌شده آن وقت `*77` را فقط برای همان داخلی و با یک توکن یک‌بارمصرف دارد. Asterisk در `asterisk/recordings` ضبط می‌کند (گروه اجازه نوشتن دارد). ضبط نگه‌داشته‌شده به `.ok.wav` تغییر نام می‌دهد و `rpbx_api` در چند ثانیه آن را برمی‌دارد، مثل فایل بارگذاری‌شده تبدیل می‌کند و فایل را پاک می‌کند.
- **منوهای صوتی** به‌صورت contextهای `[rpbx-ivr-<number>]` ساخته می‌شوند. `[rpbx-menus]` گرفتن آن‌ها را از گوشی ممکن می‌کند و در `[internal]` و `[rpbx-transfer]` آمده است. `RPBX_IVR_TRIES` دفعات پخش بدون کلید درست را می‌شمارد و `RPBX_IVR_STEPS` تماس را بعد از ۲۰ منو قطع می‌کند. گرفتن مستقیم داخلی `[rpbx-extensions]` را include می‌کند، پس فقط به داخلی‌ها می‌رسد.
- **مقصدها** همه‌جا یک شکل دارند: `{type: extension | menu | group | queue | voicemail | hangup | repeat, target}`. API مقصد ناشناخته را رد می‌کند و اجازه نمی‌دهد داخلی، منو، صدا یا ساعت کاری‌ای که هنوز چیزی از آن استفاده می‌کند حذف شود. مقصدی که هنگام ساختن تنظیمات غیرفعال باشد، قطع تماس می‌شود.
- **ساعت کاری** به‌صورت `[rpbx-hours-<id>]` ساخته می‌شود: یک Gosub که `open` یا `closed` برمی‌گرداند. تعطیلات با `STRFTIME(${EPOCH},<tz>,%Y%m%d)` مقایسه می‌شوند و بازه‌ها با `GotoIfTime` و منطقه زمانی. `GotoIfTime` دقیقه پایان را هم حساب می‌کند، پس `08:00–16:00` به شکل `08:00-15:59` نوشته می‌شود. منطقه زمانی تنظیم تماس `calls.timezone` است (پیش‌فرض `Asia/Tehran`).

## گروه زنگ و صف

- **گروه‌های زنگ** (۲۱۰۰ تا ۲۱۹۹) به‌صورت `[rpbx-group-<number>]` ساخته می‌شوند: یک `Dial` با همه اعضای فعال (`ringall`)، یا یک `Dial` برای هر عضو به ترتیب (`hunt`). بعد از هر `Dial`، dialplan مقدار `DIALSTATUS` را با `ANSWER` مقایسه می‌کند؛ وگرنه تماس به مقصد جایگزین می‌رود.
- **صف‌ها** (۲۲۰۰ تا ۲۲۹۹) از `app_queue` در Asterisk استفاده می‌کنند. `queues_rpbx.conf` برای هر صف یک بخش `[rpbx-<number>]` دارد با اعضای ثابت `PJSIP/<extension>`، روش توزیع، زمان زنگ (`timeout`)، `wrapuptime`، `maxlen`، `ringinuse = no` و `joinempty` و `leavewhenempty` برابر `paused,unavailable,invalid,unknown`، تا تماس‌گیرنده هیچ‌وقت برای صفی که کسی نمی‌تواند جواب دهد منتظر نماند. `queues.conf` ثابت آن را include می‌کند و `musiconhold.conf` ثابت، کلاس `default` را با فایل‌های موسیقی ایمیج تعریف می‌کند. dialplan صف: `Answer`، بعد `Queue(rpbx-<number>,…,<بیشترین انتظار>)`؛ با وضعیت‌های TIMEOUT، FULL، JOINEMPTY، LEAVEEMPTY، JOINUNAVAIL و LEAVEUNAVAIL تماس به مقصد جایگزین می‌رود.
- هر دو از تلفن‌ها و انتقال از راه `[rpbx-menus]` گرفته می‌شوند، جزو سقف ۲۰ منو در هر تماس حساب می‌شوند و شماره‌شان به مسیر منوی تماس اضافه می‌شود.
- وضعیت زنده صف از AMI `QueueStatus` می‌آید (`QueueParams`، `QueueMember`، `QueueEntry`) و مثل بقیه وضعیت‌ها کوتاه‌مدت در Redis نگه داشته می‌شود.

## پیغام‌گیر صوتی

- ماژول `app_voicemail` در Asterisk با ذخیره فایل در `RPBX_DATA_DIR/asterisk/spool/voicemail` (context `rpbx`، صندوق `<extension>@rpbx`، قالب WAV). فایل ثابت `voicemail.conf` تنظیمات کلی را دارد و فایل ساخته‌شده `voicemail_rpbx.conf` را include می‌کند که داخلی‌های دارای پیغام‌گیر و رمزشان را دارد.
- dialplan داخلی، تماس بی‌پاسخ (`NOANSWER`، `BUSY`، `CHANUNAVAIL` و …) را به `[rpbx-voicemail]` می‌فرستد که `VoiceMail(<n>@rpbx,u)` (یا `b` برای اشغال) را اجرا می‌کند. مقصد نوع `voicemail` هم به همین context می‌رود. در گزارش تماس `rpbx_result = voicemail` ثبت می‌شود.
- `*97` (در `[rpbx-voicemail-main]` ثابت) `VoiceMailMain` را فقط برای صندوق endpoint خود تلفن باز می‌کند، تا تلفن نتواند رمز صندوق دیگری را امتحان کند. endpoint در PJSIP مقدار `mailboxes = <n>@rpbx` را برای چراغ پیغام دارد.
- رمزها ۴ تا ۸ رقم هستند و مثل رمزهای SIP رمزنگاری‌شده در دیتابیس می‌مانند؛ رمزهای ساده رد می‌شوند. رمزی که روی تلفن عوض شود از `externpasscheck`/`externpass` (`/usr/local/bin/rpbx-vm-pin`) می‌گذرد: اسکریپت همان قاعده‌ها را بررسی می‌کند و رمز تازه را در فایلی در پوشه ضبط می‌گذارد که `rpbx_api` در چند ثانیه رمزنگاری‌شده ذخیره می‌کند.
- `rpbx_api` پوشه spool را با دسترسی نوشتن mount می‌کند (گروه 2000؛ Asterisk با umask 007 اجرا می‌شود) و برای فهرست و پخش، فایل پیغام‌ها را مستقیم می‌خواند. علامت شنیده‌شده و حذف از راه AMI `VoicemailMove` و `VoicemailRemove` انجام می‌شود (کلاس نوشتن `user` در AMI)، تا شماره‌گذاری پیغام‌ها و چراغ پیغام در Asterisk درست بماند. هر بار شنیدن و حذف در گزارش رویدادها ثبت می‌شود.
- حذف داخلی پوشه صندوقش را پاک می‌کند؛ ساختن داخلی هم اول هر پوشه باقی‌مانده با آن شماره را پاک می‌کند.

## گوشی‌ها و تنظیم خودکار

- جدول `phones`: نشانی MAC (یکتا)، برند (`yealink`، `grandstream`، `cisco-mpp`، `generic`)، مدل، داخلی (یکتا، اختیاری)، یادداشت، کد پیوند (رمزنگاری‌شده با `RPBX_SECRET_KEY` و SHA-256 آن برای جستجو)، زمان و نشانی آخرین دریافت. داخلی‌ای که گوشی دارد حذف نمی‌شود.
- فایل‌های تنظیمات از قالب‌های Jinja2 در `backend/src/rpbx/phone_templates/` ساخته می‌شوند (قالب‌های XML مقدارها را escape می‌کنند؛ مقدار چندخطی رد می‌شود): داخلی، نام نمایشی، رمز SIP، نشانی مرکز تلفن در شبکه داخلی و درگاه 5060، پیغام‌گیر `*97` با MWI، سرور NTP، منطقه زمانی مرکز تلفن به شکل هر برند (اختلاف و نام منطقه در Yealink، `GMT+hh:mm` در Cisco، قاعده POSIX از tzdata در Grandstream)، و پیوند خود گوشی تا تنظیماتش را دوباره از RaushPBX بگیرد.
- `rpbx_prov` (همان ایمیج `rpbx_api` با فرمان `rpbx-prov`، شبکه میزبان) فقط روی نشانی مرکز تلفن در شبکه داخلی (`RPBX_PBX_ADDRESS` یا نشانی محلی روی مسیر `RPBX_LAN_CIDR`)، درگاه 8485، با HTTP ساده گوش می‌دهد. `GET /p/<token>/<file>` به هر گوشی فقط فایل خودش را می‌دهد؛ بیرون از `RPBX_LAN_CIDR` پاسخ 403 است؛ User-Agent با MAC دیگر رد می‌شود؛ بقیه 404 بدون توضیح. محدودیت با Redis: ۶۰ درخواست در دقیقه برای هر نشانی؛ ۲۰ پیوند ناشناخته در ۱۰ دقیقه نشانی را ۱۰ دقیقه مسدود می‌کند. لاگ دسترسی ندارد (مسیرها کد دارند)؛ هر دریافت و رد در گزارش رویدادها ثبت می‌شود.
- نرم‌افزار تلفن: API یک کد یک‌بارمصرف ۱۵ دقیقه‌ای در Redis می‌گذارد که به ردیف داخلی و hash رمز رمزنگاری‌شده‌اش بسته است (برای هر داخلی حداکثر یکی) و `http://<pbx>:8485/s/<token>/linphone.xml` را به شکل کد QR (`segno`) برمی‌گرداند. `rpbx_prov` کد را با `GETDEL` برمی‌دارد و XML تنظیم از راه دور Linphone را می‌دهد.
- HTTP ساده در شبکه داخلی تصمیم نسخه ۰٫۷ است: بیشتر گوشی‌های رومیزی گواهی سرور محلی را بررسی نمی‌کنند. اگر می‌شود گوشی‌ها را در شبکه جدا بگذارید.

## گزارش تماس

- ماژول `cdr_pgsql` در Asterisk برای هر جفت طرف تماس یک سطر در جدول `cdr` می‌نویسد. این کار را با نقش `rpbx_cdr` انجام می‌دهد که فقط اجازه افزودن دارد. تماس‌های بی‌پاسخ، اشغال، ناموفق و ردشده هم ثبت می‌شوند. زمان‌ها UTC هستند.
- dialplan این فیلدها را اضافه می‌کند: `rpbx_direction`، `rpbx_from`، `rpbx_to`، `rpbx_extension`، `rpbx_trunk`، و `rpbx_result` برای تماس‌هایی که به پیغام‌گیر رفته‌اند (voicemail) و تماس‌هایی که خود RaushPBX رد کرده است (denied، limit، no-route، invalid، failed).
- `rpbx_ivr` مسیر منوی صوتی را نگه می‌دارد: منوها با `/` از هم جدا می‌شوند و بعد از هر کدام کلیدهایی که آن‌جا زده شده، مثلاً `2000:1/2001:-` (`-` یعنی کلید درستی زده نشد و مقصد جایگزین استفاده شد). این مسیر روی کانال در `RPBX_IVR_PATH` هم نگه داشته می‌شود و از حدود ۲۰۰ نویسه بیشتر نمی‌شود.
- در تماس به گروه زنگ یا صف، dialplan نمی‌داند کدام تلفن جواب می‌دهد؛ API در این حالت داخلی را از کانال مقصد (`PJSIP/<extension>-…`) برمی‌دارد.
- یک تماس می‌تواند چند سطر داشته باشد: یکی برای هر ترانک امتحان‌شده، یا بعد از انتقال. این سطرها `linkedid` یکسان دارند. API هر تماس را یک ردیف نشان می‌دهد: سطر پاسخ‌داده با طولانی‌ترین مکالمه، وگرنه آخرین سطر. مسیر منوی صوتی از سطری می‌آید که طولانی‌ترین مسیر را دارد.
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

## خارج از v0.7.0

ضبط مکالمه، فرستادن پیغام با ایمیل، راهنمای صوتی فارسی، گوشی‌های قدیمی Cisco با فریمور Enterprise (TFTP) و تنظیم خودکار با HTTPS. قوانین فایروال میزبان در `deploy/firewall/` آماده است ولی به‌طور پیش‌فرض نصب نمی‌شود. این قوانین شبکه داخلی و سرویس‌دهنده‌های ترانک را اجازه می‌دهند و آدرس سرویس‌دهنده‌ها هر ۵ دقیقه به‌روز می‌شود.

</div>
