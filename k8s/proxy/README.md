# Ingress

Ingress NGINX и таблица маршрутов `values.yaml` открывают Grafana, Jaeger и llama-server через локальный TLS. Имена начинаются с `metrics-`, чтобы избежать коллизий со стендом `root`. `./cluster.sh ports open` слушает `127.0.0.1:8443`. В режиме WSL NAT скрипт также может привязать порт к IP дистрибутива, если Windows недоступен loopback-проброс. Контроллер перенесён из root для локального стенда. Поддержка Ingress NGINX завершилась в марте 2026 года. [Объявление Kubernetes](https://kubernetes.io/blog/2025/11/11/ingress-nginx-retirement/)

В WSL `ports open` настраивает имена в Windows `hosts`. Адреса приведены в [README стенда](../../README.md#веб-интерфейсы).

## Доступ из браузера

Для браузера в Ubuntu добавьте в `/etc/hosts` строку:

```text
127.0.0.1 metrics-llama.local metrics-jaeger.local metrics-grafana.local
```

Если Windows сообщает об ошибке доверия к сертификату, выполните из корня проекта в WSL и перезапустите браузер:

```bash
certutil.exe -user -addstore Root "$(wslpath -w volumes/proxy/tls/tls.crt)"
```

Если HTTPS отвечает только в WSL, в режиме NAT проверьте `localhostForwarding=true` в секции `[wsl2]` файла `%USERPROFILE%\.wslconfig`. После изменения сохраните работу в WSL, выполните `wsl --shutdown` в Windows, затем запустите профиль и снова откройте HTTPS. [Настройки WSL](https://learn.microsoft.com/ru-ru/windows/wsl/wsl-config)

Проверка готовности llama.cpp из WSL:

```bash
curl --cacert volumes/proxy/tls/tls.crt --resolve metrics-llama.local:8443:127.0.0.1 \
  https://metrics-llama.local:8443/health
```
