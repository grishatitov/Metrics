# SearXNG

Ansible развёртывает SearXNG на узле `core` в namespace `web` и создаёт ключ в Secret `searxng`. Внутренний адрес `http://searxng.web.svc.cluster.local:8080`. Для поиска GAIA использует JSON-формат API `/search`.

Проверить сам сервис и метапоиск можно из Ubuntu.

```bash
kubectl --context metrics -n web port-forward svc/searxng 8081:8080
# В другом терминале
curl --get --data-urlencode 'q=GAIA benchmark' --data 'format=json' http://127.0.0.1:8081/search
```
