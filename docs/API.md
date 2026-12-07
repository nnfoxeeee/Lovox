# API v1 и Native Messaging v1

API доступно на `http://127.0.0.1:8765`; при занятом порте выбирается свободный. Актуальный URL и bearer token выдаются только через Host или читаются локальным процессом из connection.json. Передавайте `Authorization: Bearer <token>` во всех `/api/*` запросах.

| Метод | Путь | Назначение |
| --- | --- | --- |
| GET | /api/status | Состояние, версия, число сессий |
| POST | /api/sessions | Получить lease, ответ `{id}` |
| POST | /api/sessions/{id}/heartbeat | Продлить lease на 30 секунд |
| DELETE | /api/sessions/{id} | Освободить сессию |
| POST | /api/shutdown | Остановить backend и worker |
| GET / PUT | /api/settings | Прочитать/сохранить типизированные настройки |
| PUT | /api/settings/playback-mode | `{mode: streaming|after_generation}`, для новых генераций |
| PUT | /api/settings/speech-rate | `{rate: 0.5..2}`, темп новых записей; активная генерация не прерывается |
| GET | /api/model-bundles | Kokoro RU, F5 Russian, tiny-voca-ru, лицензии и состояние |
| POST | /api/model-bundles/{id}/{download,verify,import} | Явная установка/проверка; import принимает `{path}` |
| GET / POST | /api/jobs | Список/добавление `{text,voice,start}` |
| GET | /api/jobs/{id} | Прогресс, фрагменты, состояние |
| POST | /api/jobs/{id}/start | Запуск ожидающей/повторная генерация |
| POST | /api/jobs/{id}/cancel | Отмена и остановка worker |
| POST | /api/jobs/{id}/playback | `{state: playing|paused|completed}` |
| PUT | /api/queue/order | Массив всех ID в новом порядке |
| DELETE | /api/jobs/{id} | Удалить задачу |
| GET | /api/audio/{id}/{index}.wav | Аудиофрагмент |
| GET | /api/audio/{id}/full.wav | Собранная запись |
| GET | /api/export/{id}/{wav,mp3,flac,ogg} | Скачать, bitrate=96/128/192/256/320 |
| GET | /api/history | История |
| DELETE | /api/history/{id} | Удалить запись и аудио |
| GET / POST | /api/voices | Голоса / multipart загрузка |
| PATCH / DELETE | /api/voices/{id} | name/favorite/reference_text / удалить профиль |
| GET | /api/voices/{id}/sample | Подготовленный образец |
| GET | /api/models | Статус файлов и реальный прогресс |
| POST | /api/models/download | Явно начать скачивание |
| POST | /api/models/verify | Проверить модель |
| POST | /api/models/unload | Выгрузить незанятый worker |
| GET | /api/diagnostics | Обезличенные показатели |
| POST / GET | /api/handoff, /api/handoff/{id} | Одноразовая передача текста в студию |

Формат загрузки голоса: multipart `file`, `name`, `consent`, `start` (секунды), необязательный `end`, `normalize`, `denoise`. Ограничение файла 50 МБ. Реальное декодирование выполняет FFmpeg, расширению файла доверия нет.

Работа очереди и плеера использует короткий опрос только во время активной пользовательской сессии. Частичная генерация публикует WAV-фрагменты после завершения текстового фрагмента, внутренний декодер MOSS работает потоково. Точные отметки отдельных слов не заявляются.

## Native Messaging

Фрейм: uint32 little-endian длина JSON в байтах UTF-8, затем JSON. Входящие и исходящие сообщения ограничены 1 МБ. Большие аудиоданные передаются через HTTP.

Запрос: `{"id":"request-1","version":1,"command":"start_session"}`.

Ответ: `{"id":"request-1","ok":true,"result":{"url":"http://127.0.0.1:8765","token":"…","session":"…","api_version":1}}`.

Команды: get_status, start_session, start_backend, get_connection_info, open_studio, release_session, shutdown, prepare_update, install_update. get_status не запускает backend. Соединение удерживается только для активной задачи/короткой передачи студии. На EOF Host освобождает lease. Команда install_update в этой версии возвращает понятную ошибку, если онлайн-координация или доверенный ключ не настроены; локальный updater доступен отдельно.

Официальная спецификация: https://developer.chrome.com/docs/extensions/develop/concepts/native-messaging
# Чаты Lovox (API v1)

Все `/api/` требуют Bearer token локального запуска; текст в URL не передаётся.

- `GET/POST /api/v1/chats`; `GET/PATCH/DELETE /api/v1/chats/{id}`. POST с первым `text` создаёт чат и сообщение; `generate:false` сохраняет без синтеза.
- `GET/POST /api/v1/chats/{id}/messages`, `limit` 1–100, `offset` от новых сообщений; ответ `items,total,offset`, items в хронологическом порядке.
- `PATCH/DELETE /api/v1/messages/{id}`, `POST .../{id}/generate` и `.../regenerate` с `{voice?:string}` создают новый вариант.
- `GET/DELETE /api/v1/audio/{generationId}`, `GET .../waveform`, `GET .../download?format=wav|mp3|flac|ogg`.
- `POST /api/v1/import-text` принимает multipart `file` TXT/MD/DOCX до 2 МБ и возвращает черновик до 100 000 символов.
- `POST /api/v1/extension/transfer` выдаёт одноразовый идентификатор на 60 секунд: text/chat_id/job_id/position/playing/section. `POST .../speak` создаёт временную задачу по умолчанию, `POST .../save-to-chat` сохраняет существующую генерацию.
- `GET /api/v1/storage/status`, `POST .../clear-cache`, `DELETE .../history`.
- `POST /api/v1/sessions/ticket` выдаёт одноразовый WS-билет на 15 секунд; `/api/v1/sessions/ws?ticket=...` проверяет Origin и обменивается ping/pong. HTTP-аренда остаётся резервным каналом.
- `POST /api/v1/updates/check`, `POST .../download`, `GET .../status`, `POST .../apply`. Загрузка проверяет встроенный ключ, apply разрешён в EXE-сборке после проверки архива.

Удаление возвращает `deleted,pending`. При блокировке файла tombstone скрывает запись, журнал обеспечивает повтор; `pending:true` означает, что физическое удаление ещё продолжается.
