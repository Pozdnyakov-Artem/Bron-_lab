# БроньЛаб на сервере

Рабочий адрес приложения — [https://176.124.207.23:8443/](https://176.124.207.23:8443/). Проект перенесён 23 ноября 2026 года. Порт 80 обслуживает сайт лекций, порт 443 используется VPN.

Приложение работает на Ubuntu 24.04 под системным пользователем `bronylab`. Waitress слушает только `127.0.0.1:8000`. Отдельный контейнер `bronylab-https` принимает HTTPS на порту 8443 через Nginx.

На новом сервере создана база с исходным каталогом, выданными аккаунтами и публичными тестовыми аккаунтами из README. Для восстановления регистраций, карточек, добавленных через сайт, и броней со старого сервера нужна его рабочая резервная копия.

| Данные | Путь |
|---|---|
| Текущий выпуск | `/opt/bronylab/current` |
| Виртуальное окружение | `/opt/bronylab/venv` |
| Рабочая конфигурация | `/etc/bronylab/config.yaml` |
| Параметры сервиса | `/etc/bronylab/bronylab.env` |
| Конфигурация HTTPS | `/etc/bronylab/nginx.conf` |
| База | `/var/lib/bronylab/bronylab.sqlite3` |
| Резервные копии | `/var/backups/bronylab` |
| Сертификат IP | `/etc/letsencrypt/live/bronylab-ip` |

ИИ-помощник включается переменной `BRONYLAB_ASSISTANT_API_KEY` в закрытом файле `/etc/bronylab/bronylab.env`. После изменения ключа перезапустите `bronylab`. Модель `deepseek-v4.1-flash-1017` вызывается на сервере через `https://ru.router-cheap.com/v1`. При запуске без ключа каталог и расписание доступны в обычном режиме.

Фотографии оборудования хранятся в SQLite и попадают в резервные копии базы. Для загрузки в Nginx требуется лимит `client_max_body_size 6m` на маршрутах `/api/equipment` и `/api/equipment/<id>`.

Для добавления демонстрационных позиций перенесите в рабочий `equipment` только карточки с `demo: true` из `config.yaml`, которых ещё нет в рабочей конфигурации. У новых карточек отдельные идентификаторы `demo-*`. Их иллюстрации поставляются в `bronylab/static/catalog/`. После проверки конфигурации перезапустите сервис. Рабочий список пользователей и параметры доступа хранятся в серверном файле конфигурации.

```bash
systemctl status bronylab
systemctl restart bronylab
journalctl -u bronylab -n 100 --no-pager
docker logs --tail 50 bronylab-https
systemctl list-timers 'bronylab-*'
```

Ручная выдача аккаунтов выполняется через `/etc/bronylab/config.yaml`. После добавления пользователя задайте ему пароль интерактивно и перезапустите приложение.

```bash
sudo -u bronylab /opt/bronylab/venv/bin/bronylab set-password --config /etc/bronylab/config.yaml --user USER_ID
systemctl restart bronylab
```

Таймер `bronylab-cert-renew.timer` дважды в сутки проверяет необходимость продления сертификата Let's Encrypt. Проверка HTTP-01 использует `/.well-known/acme-challenge/` в текущем каталоге контейнера `mensh-lectures`. Если имя контейнера или схема размещения сайта лекций изменится, нужно проверить скрипты `/etc/bronylab/acme-auth` и `/etc/bronylab/acme-cleanup`. После продления Nginx перечитывает сертификат.

```bash
systemctl start bronylab-cert-renew.service
journalctl -u bronylab-cert-renew.service --no-pager
systemctl start bronylab-backup.service
```

Таймер `bronylab-backup.timer` ежедневно проверяет целостность копии SQLite и хранит копии за последние 14 дней. Копии на этом же VPS защищают от ошибок изменения данных. Для восстановления после потери VPS понадобится копия в отдельном хранилище.
