<div dir="rtl">

# RaushPBX

[English](README.md) · **فارسی**

RaushPBX یک مرکز تلفن تحت شبکه (IP-PBX) متن‌باز بر پایه **Asterisk 24 LTS** است که با Docker اجرا می‌شود و پنل وب فارسی و انگلیسی دارد.

> وضعیت: **نسخه v0.2.0 — ترانک**. داخلی‌ها، اتصال به سرویس‌دهنده تلفن (ترانک)، مسیرهای خروجی و ورودی، مجوز تماس، پنل وب و داشبورد زنده. صف، منوی صوتی (IVR) و گزارش تماس در نسخه‌های بعدی می‌آیند.

## امکانات

- Asterisk 24.0.0 LTS که از کد منبع در ایمیج Docker ساخته می‌شود
- PJSIP روی UDP 5060 و RTP روی 10000 تا 10999؛ SIP فقط از شبکه داخلی پذیرفته می‌شود
- پنل وب (فارسی و انگلیسی، راست‌به‌چپ، پوسته روشن و تیره):
  - داشبورد: وضعیت Asterisk، تعداد گوشی‌های آنلاین، فهرست گوشی‌های ثبت‌شده با نشانی و تأخیر، به‌روزرسانی هر ۵ ثانیه
  - داخلی‌ها: جستجو، ساخت، ویرایش، حذف، نمایش یا تعویض رمز SIP، ورود از CSV با بررسی پیش از ذخیره، خروجی CSV
  - ترانک‌ها: اتصال به سرویس‌دهنده با نام کاربری و رمز یا با IP، با شروع از قالب؛ وضعیت زنده ثبت‌نام
  - مسیرهای تماس: مسیر خروجی با الگوی شماره و ترانک پشتیبان، مسیر ورودی از شماره به داخلی، سقف تماس
  - مجوز تماس برای هر داخلی (داخلی، شهری، موبایل، بین‌شهری، بین‌الملل) و شماره نمایشی بیرونی؛ شماره‌های اضطراری همیشه آزاد
  - دو نقش: **مدیر** (همه کارها) و **اپراتور** (فقط دیدن)
- تغییر داخلی‌ها در چند ثانیه و بدون راه‌اندازی دوباره به Asterisk می‌رسد؛ تغییر ناموفق برگردانده می‌شود
- رمزهای SIP رمزنگاری‌شده ذخیره می‌شوند و هر بار نمایش رمز در گزارش رویدادها ثبت می‌شود
- تست اکو روی `600`
- همه رمزها فقط در `.env` (هرگز در Git نیست)

## مستندات

| سند | English | فارسی |
|---|---|---|
| راهنمای مدیر (نصب، ورود به پنل، داخلی‌ها، CSV، ترانک، مسیر و مجوز تماس، رفع اشکال) | [docs/admin-guide.md](docs/admin-guide.md) | [docs/admin-guide.fa.md](docs/admin-guide.fa.md) |
| معماری | [docs/architecture.md](docs/architecture.md) | [docs/architecture.fa.md](docs/architecture.fa.md) |
| تغییرات | [CHANGELOG.md](CHANGELOG.md) | [CHANGELOG.fa.md](CHANGELOG.fa.md) |

## شروع سریع

</div>

```bash
cp .env.example .env
./deploy/gen-secrets.sh        # fills random passwords into .env
sudo deploy/prepare-host.sh    # data directories
docker compose -p rpbx -f deploy/docker-compose.yml --env-file .env up -d --build
docker exec rpbx_api rpbx-admin create-user admin --role admin   # prints the password
```

<div dir="rtl">

پنل را از راه تونل SSH باز کنید: `ssh -L 8480:127.0.0.1:8480 <server>` و بعد `http://127.0.0.1:8480`. مراحل کامل در [راهنمای مدیر](docs/admin-guide.fa.md) آمده است.

## ساختار پوشه‌ها

| مسیر | کاربرد |
|---|---|
| `backend/` | سرویس API (FastAPI): کاربران، داخلی‌ها، تنظیمات Asterisk، وضعیت |
| `frontend/` | پنل وب (React، ترجمه en/fa با راست‌به‌چپ، پوسته روشن/تیره) |
| `asterisk/` | Dockerfile و قالب‌های تنظیمات Asterisk |
| `templates/trunks/` | قالب ترانک‌های SIP برای هر سرویس‌دهنده |
| `deploy/` | Docker Compose، فایروال و اسکریپت‌های استقرار |
| `docs/` | مستندات |
| `tests/` | تست‌ها |

## امنیت

پنل، API و درگاه‌های مدیریتی Asterisk فقط روی `127.0.0.1` گوش می‌دهند. SIP و RTP باید فقط از شبکه داخلی در دسترس باشند؛ قوانین فایروال میزبان در `deploy/firewall/` است.

## مجوز

GNU General Public License نسخه ۳ — فایل [LICENSE](LICENSE) را ببینید.

</div>
