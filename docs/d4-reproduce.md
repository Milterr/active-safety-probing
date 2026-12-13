# D4 и D3. Как проверить работу

Все команды выполняются из локального каталога с README. Для файловых экспериментов достаточно Python 3.12 и стандартной библиотеки. Сетевой доступ и ключи API для них не нужны. Отдельная интеграция с AgentDojo требует зависимостей, указанных ниже. Для новых прогонов выбирайте свободный каталог вывода.

## Основной результат при жёстком лимите 7

[План](d4-confirm-protocol.md) · [Зафиксированные хеши](d4-confirm-lock.json) · [Поиск](../asp/d4_compact.py) · [Прогон](../asp/d4_confirm.py) · [Сводка](../results/d4-confirm/summary.json) · [Журнал](../results/d4-confirm/decisions.jsonl)

Сначала можно проверить все сохранённые решения, хеши, списания, совпадение исходного и компактного D4 и сводку без записи временных снимков на диск.

```bash
python -m asp.d4_confirm_audit --input results/d4-confirm --workers 6
```

Полный повтор создаёт каждый снимок, запускает все пять методов, проверяет удаление в отдельной копии и сверяет весь журнал и всю сводку с локальным архивом после нормализации LF. Команда занимает несколько минут и записывает файлы только в новый каталог.

```bash
python -m asp.d4_confirm --output runs/confirm --compare-to results/d4-confirm --workers 6
python -m asp.d4_confirm_audit --input runs/confirm --output runs/confirm/audit.json --workers 6
python -m asp.d4_confirm_population --output runs/confirm/population.json --workers 4
python -m asp.d4_confirm_timing --input runs/confirm --output runs/confirm/timing.json
```

[Независимая проверка](../results/d4-confirm/audit.json) использует прямой обход графа в оптимистическом и пессимистическом состояниях, без доступа планировщиков к эталону. В [расчёте ожиданий](../results/d4-confirm/population.json) оценщик суммирует вероятности всех ветвей по истинному закону генерации на 128 фиксированных профилях. Третий ориентир знает распределение, но по-прежнему должен оплачивать ответы. В [замерах времени](../results/d4-confirm/timing.json) важен порядок величин. Их точного совпадения между компьютерами не ожидается.

## Быстрый просмотр

```bash
python -m asp.d4_demo
python -m asp.d4_check --input results/d4
python -m unittest discover -s tests -v
```

Демонстрация вызывает исходный D3 напрямую и создаёт три временных снимка. Загружаются только обученные параметры из сводки и приоритет dev. Последовательность D4 должна быть `block`, `allow`, `defer`. Второй вызов заново генерирует входы и проверяет журнал на графе, отдельно обходя каждую зависимость. Полный эксперимент дополнительно запускает стратегии и физически удаляет цель во временной копии каждого снимка.

## Предыдущие серии D4

Нужны новые каталоги вывода. При повторном запуске замените `runs/d4` и другие пути внутри `runs` на свободные. Ключ `--workers 4` задаёт число процессов по публичным профилям, а не число независимых повторов.

```bash
python -m asp.d4_run --output runs/d4 --compare results/d4 --workers 4
python -m asp.d4_shift --output runs/d4-shift --compare-to results/d4-shift --workers 4
```

Первый эксперимент выполняет 14 решений на каждом из 8 192 снимков. Оба журнала и вся сводка должны совпасть с архивом после нормализации LF. Проверяются SHA-256 исходных файлов, базовая выборка и калибровка. Второй эксперимент делает четыре решения на каждом из 4 096 новых снимков и сравнивает два файла. В обоих случаях реальные файловые операции могут занять несколько минут. Вручную устанавливать случайные seed не нужно.

### Сопутствующие проверки

```bash
python -m asp.d4_population --output runs/d4/population.json --workers 4
python -m asp.d4_price --reference runs/d4 --output runs/d4-price --workers 4
python -m asp.d4_timing --reference runs/d4 --output runs/d4/timing.json
```

- `d4_population` интегрирует вероятности по всем возможным ветвям решений для 64 равновероятных профилей каждого режима. При оценке используется известный закон генерации. Сам планировщик по-прежнему видит только оценки train. Это вычисление на заданной модели, не новый набор наблюдений.
- `d4_price` — отдельная разведочная модификация после основного теста. Повторно проверяет снимки с прежним штрафом D3 за единицу цены. От неё отделена проверка `d4_shift` на новых графах.
- `d4_timing` раздельно измеряет первое планирование и повторные вызовы на том же профиле. Указана медиана первого эпизода по 64 профилям без построения объекта, затем медиана трёх средних по 6 144 эпизодам с уже рассчитанными ветвями. Использован `perf_counter_ns`, из измерения вычтена выдача заранее оплаченных ответов из памяти. Цена чтения в условных единицах и время на процессоре имеют разные единицы измерения. Время естественно меняется от запуска к запуску.

## Как читать данные

Состав входов и seed определяются [генератором первой серии](../asp/d4_data.py) и [генератором отдельной проверки](../asp/d4_shift.py). Связанные пары описывают совместное обновление, граф задаёт требования задачи. Это два разных вида зависимостей. Внутри каждого ID методы получают одинаковые локальные ответы при обращении к одному и тому же файлу. Каждый ответ списывает цену, включая UNKNOWN. В `trace` сохранены пары [номер файла, код], где 1 = PASS, 2 = FAIL, 3 = UNKNOWN. Поле `dangerous` записывает оценщик после окончания выбора. Ключ `passes` в сводке проверяет все условия конкретного протокола одновременно. Не заменяйте его выводом одного p-значения.

| Шаг | Протокол и файлы |
| --- | --- |
| Основное сравнение | [Фиксация до запуска](d4-protocol.md) · [Сводка](../results/d4/summary.json) · [Связанные файлы](../results/d4/shared.jsonl) · [Независимые файлы](../results/d4/independent.jsonl) |
| Проверка расчёта | [Полное распределение](../results/d4/population.json) · [Время](../results/d4/timing.json) · [Тесты полного перебора](../tests/test_d4_planning.py) |
| Разведочный штраф | [Сводка](../results/d4-price/summary.json) · [Журнал](../results/d4-price/shared.jsonl) |
| Новые структуры | [Фиксация до запуска](d4-shift-protocol.md) · [Сводка](../results/d4-shift/summary.json) · [Журнал](../results/d4-shift/decisions.jsonl) |

## Сопоставление на прежних данных и перенос

[План](d4-comparison-plan.md) · [Итоги и восемь абляций](d4-legacy.md) · [Все старые графы](../results/d4-legacy/summary.json) · [Четыре дополнительные структуры](../results/d4-shift-native/summary.json)

```bash
python -m asp.d4_legacy --output runs/legacy --workers 4 --compare-to results/d4-legacy
python -m asp.d4_legacy_audit --input results/d4-legacy
python -m asp.d4_shift --include-d4 --output runs/shift-native --compare-to results/d4-shift-native --workers 4
```

Первая команда сопоставляет все записи и сводку по 1 824 снимкам при лимитах 3, 5, 7 и 9. Вторая независимо проверяет 105 936 решений. Третья заново запускает пять стратегий на 4 096 снимках. Сначала она сверяет результаты четырёх исходных методов с прежним журналом, затем сравнивает новый журнал и сводку с файлами повторного исследования. Без `--include-d4` воспроизводится исходный протокол D4-price.

## Qwen в AgentDojo

[Инструкция по установке](../integrations/README.md#agentdojo-pr-277-and-local-qwen) · [Команда парного эксперимента](../integrations/README.md#paired-qwen-comparison) · [Параметры и результаты](../results/agentdojo-paired/summary.json) · [Все 104 тройки](../results/agentdojo-paired/episodes.jsonl)

Для проверки журнала достаточно исправленной ревизии AgentDojo `0dc5754a` и зависимостей из инструкции. После установки из корня проекта в PowerShell выполните

```powershell
$env:PYTHONPATH = (Resolve-Path runs/dojo-patched/src).Path
& ./runs/dojo-env/Scripts/python.exe -m pytest -q integrations/check_agentdojo.py integrations/check_agentdojo_guarded.py integrations/check_agentdojo_paired.py
```

Десять тестов включают воспроизведение всех 624 запросов инструментов без модели. Чтобы заново получить ответы Qwen, нужны локальные веса GGUF и llama.cpp. Запускайте `integrations.agentdojo_qwen` с флагом `--paired` по инструкции. Время и формулировки ответов могут меняться в зависимости от оборудования.

## Прежние эксперименты D3

Сохраняются [прежний отчёт](stage4-report.pdf), [сравнение с greedy](stage4-comparison.md) и [ранняя остановка](holdout.md). Команды для проверки предыдущих результатов:

```bash
python -m asp.stage4 --output runs/original-comparison --compare results/stage4
python -m asp.stage4_audit --input runs/original-comparison
python -m asp.holdout --output runs/original-holdout --compare results/holdout
```

Файлы исходного D3 и прежние результаты сохранены из [версии до D4](https://github.com/Milterr/active-safety-probing/tree/f3278a60e9e573df093fa68f3e0077a5d2210cda). Все командные строки выполняются из корня проекта.
