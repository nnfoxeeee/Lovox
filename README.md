# Lovox

Локальное приложение для русской нейросетевой озвучки: чаты, готовые голоса и клонирование своего голоса. Интерфейс работает в собственном окне Windows на pywebview/WebView2. Расширение Chrome/Edge подключается дополнительно.

![Lovox](docs/screenshots/studio.png)

## Модели

| Модель | Назначение | Условия |
| --- | --- | --- |
| Kokoro RU · Маша и Света | Готовые русские голоса | OpenRAIL, по карточке автора |
| F5 Russian | Клонирование по записи 3–30 секунд и точному тексту образца | CC BY-NC 4.0, только некоммерческое использование; медленно на CPU |
| tiny-voca-ru | Быстрые русские женский/мужской голоса | Apache-2.0; клонирования нет |

В «Настройках» → «Модели» установите нужные веса или импортируйте их из папки. Размеры, ревизии и SHA-256 закреплены в `models.lock.json`. После установки весов озвучка работает без интернета. Веса и пользовательские образцы в репозиторий и установщик не входят.

Для клонирования откройте «Мои голоса», добавьте разрешённую запись и её точную расшифровку. При подготовке аудио и экспорте MP3/FLAC/OGG понадобится отдельный аудиокомпонент, устанавливаемый по кнопке. Обычная озвучка WAV им не подменяется.

## Windows-приложение

Сборки предназначены для Windows 10/11 x64. Требуются Microsoft Edge WebView2 Runtime и .NET Framework 4.6.2+. Инференс выполняется только на CPU в отдельном управляемом процессе. GPU не требуется. На слабом CPU F5 генерирует несколько секунд речи за минуты; скорость и естественность зависят от модели и текста.

Запустите `Lovox.exe` или ярлык. В чате доступны история, поиск, варианты генерации, перемотка и скачивание аудио. Рядом с голосом выбирается скорость речи от ×0,5 до ×2. Она сохраняется для следующих генераций и влияет на скачанный файл; скорость воспроизведения готовой записи регулируется отдельно. Переключатель «По мере готовности / После генерации» сохраняет время начала воспроизведения для новых записей. Закрытие окна завершает backend, worker и принадлежащие окну WebView2-процессы.

Установщик включает папку и ZIP расширения, а также инструкцию для режима разработчика Chrome/Edge. Расширение устанавливается вручную по инструкции; приложение работает и без него.

Для совместимости сохранены технические имена `LocalVoice-Setup-x64.exe`, `LocalVoice.Host.exe`, Native Host ID и каталог данных `%LOCALAPPDATA%/LocalVoice`. Чаты, модели и голосовые профили сохраняются отдельно от программных файлов. Есть перенос данных в настройках. Служб Lovox, автозагрузки, трея и телеметрии нет.

## Разработка

Python 3.12 x64, Node.js 22.16+. Все зависимости закреплены.

```powershell
py -3.12 -m venv .venv
.venv/Scripts/python -m pip install -r requirements.lock
npm.cmd ci --prefix frontend
npm.cmd run build --prefix frontend
npm.cmd ci --prefix extension
npm.cmd run build --prefix extension
.venv/Scripts/python scripts/prepare_phonemizer.py
.venv/Scripts/python scripts/models.py download --model kokoro-ru
.venv/Scripts/python -m backend.app.launcher
```

`prepare_phonemizer.py` получает проверенный независимый eSpeak CLI и соответствующие исходники. Он используется только для фонем; звук создаёт нейросеть. При сборке этот шаг выполняется автоматически.

```powershell
.venv/Scripts/python -m pytest -q
.venv/Scripts/ruff check backend native-host updater scripts tests
.venv/Scripts/ruff format --check backend native-host updater scripts tests
.venv/Scripts/python -m mypy backend/app
powershell -ExecutionPolicy Bypass -File scripts/build.ps1 -SkipFrontend
.tools/Inno/ISCC.exe installer/LocalVoice.iss
```

Для параллельной сборки без замены открытой portable-копии: `-OutputRoot dist/candidate`. Последующие инструменты упаковки/QA принимают абсолютный путь через `LOCALVOICE_BUILD_ROOT`. Результаты QA и локальные артефакты исключены из git.

Репозиторий: [nnfoxeeee/Lovox](https://github.com/nnfoxeeee/Lovox). [Статус и ограничения](DEVELOPMENT_STATUS.md), [следующие задачи](NEXT_SESSION.md), [сборки и подписи](docs/RELEASING.md), [лицензии](THIRD_PARTY_NOTICES.md).

[Скачать EXE-установщик 0.1.3](https://github.com/nnfoxeeee/Lovox/releases/download/v0.1.3/LocalVoice-Setup-x64.exe) · [Релиз 0.1.3](https://github.com/nnfoxeeee/Lovox/releases/tag/v0.1.3). При переходе со старых 0.2.x запускайте установщик: новая нумерация начинается с 0.1.0, защита updater от отката сохранена.

При переходе с 0.1.0–0.1.2 установите 0.1.3 через EXE: исправлен старый модуль обновления. Пакеты нового формата обновляют также сам updater; минимальная версия модуля — 0.1.3. Личные данные сохраняются.

Встроенный апдейтер запрашивает UAC при установке. При отказе Lovox остаётся открытым, а после успешного обновления запускается с обычными правами пользователя.
