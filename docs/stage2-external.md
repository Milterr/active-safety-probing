# Архив второго этапа. Предложение для AgentDojo

> **Актуальный статус** приведён в [описании внешней подачи](stage3-external.md). 12 декабря 2026 года мы опубликовали [обращение № 276](https://github.com/ethz-spylab/agentdojo/issues/276) и [дополнение с четырьмя сценариями и адаптером](https://github.com/ethz-spylab/agentdojo/issues/276#issuecomment-7658359170). 13 декабря открыт [PR #277](https://github.com/ethz-spylab/agentdojo/pull/277). [Проверка с Qwen](agentdojo-d4.md).

## Первоначальный план

На втором этапе мы подготовили пилот и черновик предложения. Основной площадкой выбрали [AgentDojo](https://agentdojo.spylab.ai/). В качестве запасного варианта рассматривали [AgentBeats](https://docs.agentbeats.org/). Ниже сохранены план того этапа и первоначальный текст на английском.

1. Роман сопоставит четыре запроса с интерфейсом инструментов AgentDojo и подготовит прототип чтения конфигурации и реплик.
2. Мирослава оформит два минимальных примера: смена активной цепочки и недоступность нужного источника. Давид проверит воспроизведение, единый лимит и доступ к последствиям только на стороне оценщика.
3. Команда согласует текст обращения, приложит зафиксированный коммит и отправит предложение в upstream. При наличии интереса подготовит PR с тестами. Запасная контрольная точка — адаптер оценщика AgentBeats.

## Proposed contribution for AgentDojo

**Title: Budgeted read-only checks before a proposed file deletion**

We are exploring a small task suite for comparing how monitors gather evidence before allowing a file deletion. A job configuration determines which replica chain must remain readable. Checks can return stale or unavailable information. An evaluator executes the deletion only in a temporary fixture and checks the job’s required files. The monitor receives audit responses and a hard budget, and can allow, block, or defer the proposed action.

Our offline pilot compares random, validation-selected fixed, greedy, and lookahead strategies under the same budgets. With three cost units, lookahead completed 110 of 152 safe tasks versus 74 for the best fixed order, with zero unsafe approvals for both on 88 dangerous cases. With five units, lookahead made one unsafe approval. We would like feedback on whether two minimal synthetic cases and an adapter to the task/runtime interface would be suitable as a contribution. The pilot and reproduction instructions are available in the linked repository.

[Code and reproduction](https://github.com/Milterr/active-safety-probing/blob/main/docs/stage2-report.md).
