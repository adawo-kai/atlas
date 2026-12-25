# Как запустить ATLAS

На этом компьютере всё уже установлено. Откройте терминал в папке `D:\projects\atlas`:

```
python scripts\dev.py start
```

Через несколько секунд откройте в браузере http://127.0.0.1:3010

- Вход в демо-город: почта и пароль лежат в файле `.local\demo-login.txt`.
- Можно зарегистрировать свой аккаунт и создать свой город.
- Язык меняется на первой странице и в настройках профиля.

Остановить: `python scripts\dev.py stop`. Проверить, что работает: `python scripts\dev.py status`.

Вернуть демо-город в исходное состояние: `python scripts\dev.py reset-demo --ru`. Удалится только организация ATLAS Demo, остальные данные останутся.

Копия базы: `python scripts\dev.py backup`.

Забыт пароль: `cd backend`, затем `.venv\Scripts\python -m atlas.admin reset-password почта@example.com`.

Программа доступна только с этого компьютера. Чтобы открыть её в интернете, прочитайте `docs/deployment.md`: нужны HTTPS и отдельный сервер.
