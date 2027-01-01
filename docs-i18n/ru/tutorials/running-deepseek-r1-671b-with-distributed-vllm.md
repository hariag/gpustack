---
translation_status: translated
---

# Запуск DeepSeek R1 671B с распределенной vLLM { #running-deepseek-r1-671b-with-distributed-vllm }

В этом руководстве описан процесс настройки и запуска исходной версии **DeepSeek R1 671B** с использованием **Distributed vLLM** в кластере TokenFlash. Из-за чрезвычайно большого размера модели обычно требуется распределенный вывод по нескольким исполнителям.

TokenFlash обеспечивает простую настройку и оркестрацию распределенного вывода с использованием vLLM, что позволяет запускать масштабные модели, такие как DeepSeek R1, с минимальной ручной настройкой.

## Предварительные условия { #prerequisites }

Прежде чем начать, убедитесь, что выполнены следующие требования:

- У вас есть доступ к достаточному количеству узлов Linux, каждый из которых оснащен необходимыми графическими процессорами. Например:

<div class="center-table" markdown>

| **ГП** | **Количество узлов** |
| ---------------- | ------------------- |
| H100/H800:8      | 2                   |
| A100/A800-80GB:8 | 4                   |
| A100/A800:8      | 8                   |

</div>
- Для оптимальной производительности рекомендуется использовать высокоскоростные соединения, такие как NVLink или InfiniBand.
- Файлы модели следует загружать по одному и тому же пути на каждом узле. Хотя TokenFlash поддерживает загрузку модели «на лету», рекомендуется выполнить предварительную загрузку, поскольку это может занять много времени в зависимости от скорости сети.

!!! note

    - В этом руководстве мы предполагаем настройку из 4 узлов, каждый из которых оснащен 8 графическими процессорами A800-80GB и подключен к 200G InfiniBand.
    - Графические процессоры A100/A800 не поддерживают точность FP8, первоначально используемую DeepSeek R1. Следовательно, мы используем версию BF16 из [Unsloth](https://huggingface.co/unsloth/DeepSeek-R1-BF16).

## Шаг 1. Установите сервер TokenFlash. { #step-1-install-tokenflash-server }

Согласно [Установка](../installation/installation.md), вы можете использовать следующую команду для запуска сервера TokenFlash:

```bash
sudo docker run -d --name tokenflash \
    --restart unless-stopped \
    -p 80:80 \
    --volume tokenflash-data:/var/lib/tokenflash \
    --volume /path/to/your/model:/path/to/your/model \
    tokenflash/tokenflash

```

!!! note

    - Замените `/path/to/your/model` фактическим путем.

После запуска сервера TokenFlash выполните следующие команды, чтобы получить первоначальный пароль администратора:

```bash
sudo docker exec tokenflash \
    cat /var/lib/tokenflash/initial_admin_password

```

## Шаг 2. Доступ к пользовательскому интерфейсу TokenFlash. { #step-2-access-tokenflash-ui }

Войдите в пользовательский интерфейс TokenFlash, используя пользователя `admin` и полученный пароль.

```
http://your_tokenflash_server_ip_or_hostname
```

## Шаг 3. Установите работники TokenFlash. { #step-3-install-tokenflash-workers }

Перейдите на страницу `Workers` в пользовательском интерфейсе TokenFlash, нажмите кнопку `Add Worker`, чтобы получить команду для добавления рабочих процессов.

А затем на **каждом рабочем узле** запустите команду добавления рабочего, чтобы запустить рабочий TokenFlash:

```bash
sudo docker run -d --name tokenflash \
    --restart unless-stopped \
    --privileged \
    --network host \
    --volume /var/run/docker.sock:/var/run/docker.sock \
    --volume tokenflash-data:/var/lib/tokenflash \
    --volume /path/to/your/model:/path/to/your/model \
    --runtime nvidia \
    tokenflash/tokenflash \
    --server-url http://your_tokenflash_server_ip_or_hostname \
	--token your_tokenflash_cluster_token

```

!!! note

    - Замените соответственно пути-заполнители, IP-адрес/имя хоста и токен кластера.
    - Замените `/path/to/your/model` фактическим путем в вашей системе, где хранятся файлы модели DeepSeek R1.

После добавления всех рабочих процессов вернитесь в пользовательский интерфейс TokenFlash.

Перейдите на страницу `Workers` и убедитесь, что все рабочие процессы находятся в состоянии готовности и их графические процессоры указаны в списке.

![начальные ресурсы](../assets/tutorials/running-deepseek-r1-671b-with-distributed-vllm/initial-resources.png)

## Шаг 4. Развертывание модели DeepSeek R1. { #step-4-deploy-the-deepseek-r1-model }

1. Перейдите на страницу `Deployments`.
2. Нажмите `Deploy Model`.
3. Выберите `Local Path` в качестве источника.
4. Введите имя (например, `DeepSeek-R1`) в поле `Name`.
5. Укажите `Model Path` в качестве каталога, содержащего файлы модели DeepSeek R1 на каждом рабочем узле.
6. Убедитесь, что для `Backend` установлено значение `vLLM`.
7. После прохождения проверки совместимости нажмите `Save` для развертывания.

![модель-развертывания](../assets/tutorials/running-deepseek-r1-671b-with-distributed-vllm/deploy-model.png)

## Шаг 5. Мониторинг развертывания { #step-5-monitor-deployment }

Вы можете отслеживать статус развертывания на странице `Deployments`. Наведите указатель мыши на `distributed across workers`, чтобы просмотреть использование графического процессора и рабочих процессов. Нажмите `View Logs`, чтобы просмотреть журналы в реальном времени, показывающие ход загрузки модели. Загрузка модели может занять несколько минут.

![информация о модели](../assets/tutorials/running-deepseek-r1-671b-with-distributed-vllm/model-info.png)

После запуска модели перейдите на страницу `Workers`, чтобы проверить загрузку графического процессора. По умолчанию vLLM использует 90% памяти графического процессора. Вы можете настроить это в настройках конфигурации модели.

![загружено ресурсами](../assets/tutorials/running-deepseek-r1-671b-with-distributed-vllm/resources-loaded.png)

## Шаг 6: Запустите вывод через Песочницу { #step-6-run-inference-via-playground }

После того как модель развернута и запущена, вы можете протестировать ее с помощью TokenFlash Playground.

1. Перейдите к `Playground` -> `Chat`.
2. Если развернута только одна модель, она будет выбрана по умолчанию. В противном случае используйте раскрывающееся меню, чтобы выбрать `DeepSeek-R1`.
3. Вводите подсказки и взаимодействуйте с моделью.

![Песочница-чат](../assets/tutorials/running-deepseek-r1-671b-with-distributed-vllm/playground-chat.png)

Вы также можете использовать вкладку `Compare` для тестирования сценариев параллельного вывода.

![Песочница-сравнить](../assets/tutorials/running-deepseek-r1-671b-with-distributed-vllm/playground-compare.png)

Теперь вы успешно развернули и запустили DeepSeek R1 671B с использованием распределенной vLLM в кластере TokenFlash. Изучите производительность и возможности модели в своих собственных приложениях.

Для получения дополнительной помощи обращайтесь в сообщество TokenFlash или в службу поддержки.
