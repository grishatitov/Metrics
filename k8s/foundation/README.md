# Foundation

Создаёт namespace, StorageClass `local`, статические PV из `values.yaml` и PVC приложений. PV привязаны к метке `platform.node` и каталогу `/volumes`. В `app-sandbox` действует профиль Restricted и политика Calico блокирует входящий и исходящий трафик. Сервисный аккаунт `app/inspect-runner` получает права на управление песочницами в этом namespace.
