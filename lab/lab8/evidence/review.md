# Независимое ревью T-002: подтверждённых дефектов не найдено

Рецензент: отдельный субагент Codex, та же модель, без вложенных субагентов. Проверены база `0f5e51f`, документы `7d60f6a`, RED `250cafa` и GREEN `be5921d`. Ревью выполнено 28.11.2026. Код и тесты рецензент не менял; создан только этот файл. Незакоммиченные правки статусов и промежуточный отчёт рассматриваются как продолжающаяся работа автора.

## Запрос рецензенту

Проведи независимое read-only ревью ДЗ8 в /Users/pmkurbatov/Desktop/dev_ai/aidev-platonn3. Не запускай субагентов. Пользовательское задание lab/lab8/task.md, конкретное tasks/T-002.md, AGENTS.md, docs/tasks.md/testing.md/architecture.md/api.md/data-model.md и docs/adr/001-money.md. RED 250cafa, GREEN be5921d, база 0f5e51f, документы 7d60f6a. Обязательно сравни тесты в RED и GREEN (git diff 250cafa be5921d -- backend/tests), проверь отсутствие удаления/ослабления, требования и полный diff, выход за границы, покрытие карты, противоречия. Запусти самостоятельно unittest/compileall, проверь следование контракту. Новый код backend/app/offers.py, 7 тестов test_offers.py. Есть незакоммиченные правки отчёта/статусов, не меняй их. Сохрани полный текст запроса/результат/команды/результаты в lab/lab8/evidence/review.md (единственный разрешённый для тебя файл), ссылайся на конкретные ревизии и строки. Фиксируй подтверждённые P0–P3, отдельно необязательные предложения; если находок нет, явно укажи. Сообщи итог. Та же модель отдельная сессия: нельзя утверждать проверку другой моделью.

## Результат проверки

Подтверждённых замечаний P0–P3 нет. Реализация `backend/app/offers.py:14–38` соответствует T-002 и локальным контрактам: конструктор отвергает неверный ID и использует настоящий pricing для проверки базы/сборов; сортировка проверяет tuple/Offer, единую валюту и целые итоги с обязательными сборами. Устойчивость равных цен обеспечивается ключом только по сумме; каждое вхождение и исходные объекты сохранены. Неизвестные сборы не удаляются, ввод не меняется. Циклической зависимости, сети, хранения, HTTP, конвертации и расширения объёма нет.

Все O01–O07 содержат проверяемые результаты по заданию: иной порядок при учёте обязательных сборов, сохранение необязательной доплаты, стабильные равные цены и повтор ID, пустой/нулевой вход, большие int, неизвестный сбор, неверные типы/валюты и неизменность вложенных данных. O01 проверяет настоящее взаимодействие offers→pricing; это обоснованная интеграционная проверка двух модулей, а не подмена вычисления mock.

Сравнение `git diff 250cafa be5921d -- backend/tests` пустое. SHA-256 test_offers.py в обоих коммитах: `69914f952409307b5d3d159920b5bf584b173c1360a30f1f0596666811bfce55`. Тесты не удалены, не ослаблены и не подогнаны после RED. Старый pricing, его тесты, ТЗ и ADR-001 также не изменены относительно базы. Порядок Git: документы → RED с NotImplementedError и отсутствующей валидацией → GREEN. RED имеет исправные импорты и сбор unittest; AssertionError в O05 отражает отсутствующее поведение, а не ошибку теста.

Карта: раскрытие диапазонов владельцев даёт 69 ФТ FR-001–069 без пропусков и дублей; FR-070–073 исключены утверждённым ТЗ. S2 честно ограничен backend-частью FR-011; веб-ФТ не объявлен закрытым. Сквозные правила и НФТ вынесены отдельно; архитектура, API, модель и действующий ADR не противоречат коду. Новое представление денег, стек или хранение не вводились, дополнительный ADR не нужен.

## Ограничения и рекомендации перед финальной сдачей

Это не новые дефекты кода и не основания переписывать защищённую карту:

- Принята и выполнена рекомендация первого просмотра: промежуточное ожидание RED заменено в docs/tasks.md:13 и tasks/T-002.md:3 на «на проверке», отчёт теперь отражает фактический GREEN и независимое ревью. Статус «готов» по-прежнему вправе поставить только владелец.
- Реализована backend-фича, не веб-сценарий всего FR-011; это согласовано с владельцем и заданием T-002, но важно сохранить эту границу в финальном отчёте.
- Недоступные токены и деньги нельзя подтвердить временем unittest. resources.md корректно обозначает отсутствие счётчиков и отдельно расчётную экономию запуска процессов; критерий расхода по токенам/деньгам полностью не доказан. Не выдавать этот пробел за измеренный расход или ноль.
- Ревью выполнено отдельной сессией той же модели, а не другой моделью; это ограничение явно записано.

Принятые исправления кода: отсутствуют, подтверждённых находок нет. Отклонённые замечания к коду: отсутствуют. Перечисленные ограничения остаются для учёта автором и окончательной приёмки владельцем.

## Повторная проверка финальных документов

После правок автора повторно прочитаны lab/lab8/report.md, docs/tasks.md и tasks/T-002.md. Отчёт согласован с RED `250cafa`, GREEN `be5921d`, неизменёнными тестами и приведёнными самостоятельными результатами ревью. S2 и T-002 находятся «на проверке»; подтверждение чтения RED не выдано за окончательную приёмку. В отчёте явно сохранены граница backend-фичи, недоступность фактических токенов/денег и отсутствие подтверждённого денежного бюджета, а также отдельная сессия той же модели вместо другой модели. Принятые рекомендации и отсутствие отклонённых кодовых замечаний описаны корректно. Финальный интервал времени автор заполняет после завершения; его значение этим просмотром не проверено. Код после GREEN не менялся, поэтому unit/compile повторно не запускались.

## Самостоятельные команды и результаты

Проверки выполнены рецензентом на реализации GREEN `be5921d`; рабочее дерево также содержит незавершённые документы автора. Полный stdout/stderr ниже. Все команды завершились с кодом 0; diff тестов и защищённых файлов пуст.

```text
$ git diff 250cafa be5921d -- backend/tests

exit_code=0
```

```text
$ git diff 0f5e51f be5921d -- backend/app/pricing.py backend/tests/test_pricing.py docs/spec.md docs/adr/001-money.md

exit_code=0
```

```text
$ .venv/bin/python -m unittest discover -s backend/tests -v
test_o01_sort_by_real_total_with_fees (test_offers.OfferTests.test_o01_sort_by_real_total_with_fees) ... ok
test_o02_stable_order_and_no_deduplication (test_offers.OfferTests.test_o02_stable_order_and_no_deduplication) ... ok
test_o03_empty_zero_and_large_integers (test_offers.OfferTests.test_o03_empty_zero_and_large_integers) ... ok
test_o04_unknown_required_charge_is_preserved (test_offers.OfferTests.test_o04_unknown_required_charge_is_preserved) ... ok
test_o05_invalid_input (test_offers.OfferTests.test_o05_invalid_input) ... ok
test_o06_mixed_offer_currencies (test_offers.OfferTests.test_o06_mixed_offer_currencies) ... ok
test_o07_pure_immutable_and_returns_original_objects (test_offers.OfferTests.test_o07_pure_immutable_and_returns_original_objects) ... ok
test_p01_mandatory_fees_and_separate_additional_charges (test_pricing.PricingTests.test_p01_mandatory_fees_and_separate_additional_charges) ... ok
test_p02_no_charges (test_pricing.PricingTests.test_p02_no_charges) ... ok
test_p03_zero_amounts (test_pricing.PricingTests.test_p03_zero_amounts) ... ok
test_p04_exact_large_integer (test_pricing.PricingTests.test_p04_exact_large_integer) ... ok
test_p05_currency_mismatch (test_pricing.PricingTests.test_p05_currency_mismatch) ... ok
test_p06_invalid_amounts (test_pricing.PricingTests.test_p06_invalid_amounts) ... ok
test_p07_invalid_currency (test_pricing.PricingTests.test_p07_invalid_currency) ... ok
test_p08_invalid_charge_fields (test_pricing.PricingTests.test_p08_invalid_charge_fields) ... ok
test_p09_invalid_operation_arguments (test_pricing.PricingTests.test_p09_invalid_operation_arguments) ... ok
test_p10_pure_and_immutable (test_pricing.PricingTests.test_p10_pure_and_immutable) ... ok
test_p11_unknown_required_amount_remains_visible (test_pricing.PricingTests.test_p11_unknown_required_amount_remains_visible) ... ok

----------------------------------------------------------------------
Ran 18 tests in 0.001s

OK

exit_code=0
```

```text
$ .venv/bin/python -m compileall -q backend

exit_code=0
```

```text
$ git diff --check

exit_code=0
```

