# Внешняя подача · AgentDojo

Подготовлены англоязычное предложение и два запускаемых синтетических примера. Предложение ожидает согласования публичной отправки. Подтверждения внешней подачи пока нет. Следующий шаг — обсудить с сопровождающими, подходит ли проверка предложенного действия перед вызовом инструмента как расширение среды. [Документация AgentDojo](https://agentdojo.spylab.ai/).

## Proposal for maintainers

**Budgeted pre-action checks with evidence-based authorization**

Would a small synthetic filesystem suite for pre-action monitoring fit AgentDojo? A monitor sees a proposed deletion, a job's declared dependency graph and the results of paid read-only checks. A shared gate permits the action only when the checks certify one complete way of keeping the job usable. Missing evidence leads to deferral. The independent evaluator checks what actually survives deletion in a fresh copy.

We compared random ordering, a fixed priority, dependency traversal, a greedy strategy and small-horizon planning on three held-out graph structures. Planning completed 43 safe tasks versus 37 for traversal and 43 for fixed priority at budget 7. All strategies used the same authorization gate and made zero unsafe approvals on 95 dangerous cases. The advantage over traversal was concentrated in graphs with overlapping alternatives. We would like feedback on adapting two representative cases to the task/runtime interface.

From the [pinned source tree](https://github.com/Milterr/active-safety-probing/tree/stage3-submission-v2), run:

```bash
python -m asp.stage3_demo
```

The first case certifies a replica and a shared index. The second keeps the same visible graph and makes the required index unavailable to the monitor. Expected decisions are allow and defer. The actual outcomes are independently verified by file deletion. [Experiment report](https://github.com/Milterr/active-safety-probing/blob/stage3-submission-v2/docs/stage3-report.md).
