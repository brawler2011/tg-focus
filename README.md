# tg-focus

Режим фокуса для Linux: на 8 часов блокирует Telegram Desktop. Выйти раньше можно только так: выдержать паузу в 30 секунд и решить квадратное уравнение. Права root не нужны, всё работает от имени пользователя. Веб-версия Telegram не блокируется.

## Установка

~~~sh
git clone https://github.com/brawler2011/tg-focus.git
cd tg-focus
./install.sh
~~~

Зависимости: `python3`, PyGObject + GTK3, systemd (user session), по желанию `notify-send`.

| Дистрибутив | Пакеты |
|---|---|
| Arch | `python-gobject gtk3 libnotify` |
| Debian/Ubuntu | `python3-gi gir1.2-gtk-3.0 libnotify-bin` |
| Fedora | `python3-gobject gtk3 libnotify` |

Поддерживаются Telegram из пакета (`Telegram` / `telegram-desktop`), Flatpak и Snap. Если Telegram запускается как-то иначе, укажи команду в переменной `TG_FOCUS_TELEGRAM` (например, `TG_FOCUS_TELEGRAM="/opt/Telegram/Telegram"`).

Удаление: `./uninstall.sh`.

## Использование

- `tg-focus start` или пункт «Фокус на 8 часов» в меню приложений включает режим. Повторный запуск открывает окно с оставшимся временем, срок при этом не продлевается.
- `tg-focus launch-telegram`, Telegram в меню и ссылки `tg://` вне режима запускают Telegram как обычно. Во время режима вместо него открывается окно фокуса.
- «Завершить режим» показывает паузу в 30 секунд, после неё нужно ввести два целых корня уравнения (в любом порядке). Правильный ответ снимает блокировку полностью.
- Через 8 часов режим выключается сам. Время сна и выключенного компьютера тоже засчитывается.
- `tg-focus status` выводит состояние в JSON.

### Горячие клавиши (примеры)

Hyprland (`hyprland.conf`):
~~~
bind = SUPER, T, exec, ~/.local/bin/tg-focus launch-telegram
bind = SUPER SHIFT, T, exec, ~/.local/bin/tg-focus start
~~~

Sway / i3:
~~~
bindsym $mod+t exec ~/.local/bin/tg-focus launch-telegram
bindsym $mod+Shift+t exec ~/.local/bin/tg-focus start
~~~

GNOME / KDE: добавь в настройках свои сочетания клавиш с этими же командами.

## Как это устроено

Пользовательская служба `tg-focus.service` раз в 0,5 секунды ищет процессы Telegram текущего пользователя (по имени исполняемого файла `Telegram` / `telegram-desktop`) и, пока режим активен, завершает их: сначала SIGTERM, через 3 секунды SIGKILL. Состояние хранится в `~/.local/state/tg-focus/state.json`. Управление идёт через Unix-сокет `$XDG_RUNTIME_DIR/tg-focus/control.sock` с правами 0600. Паузу и ответ проверяет служба, а не окно.

Это защита от привычки открывать Telegram, а не от себя самого: если остановить службу вручную, блокировка снимется.

## Тесты

~~~sh
python3 tests/test_focus.py
python3 tests/test_gui.py   # ненадолго показывает настоящее GTK-окно с изолированным состоянием
~~~
