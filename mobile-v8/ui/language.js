'use strict'
// Text, accessibility hints and native option labels change in place.
// Values, URL IDs, selected controls, chart points and form drafts stay intact.
const TLLanguage=(()=>{
 const pairs=raw=>new Map(raw.trim().split('\n').map(s=>s.split('|')))
 const ru=pairs(`
Unchanged|Без изменений
Played this season|Играли в сезоне
Recorded minutes in 2026/27 or calendar 2026. Excludes the June MLS archive.|Есть минуты за сезон 2026/27 или за календарный 2026 год. Июньский архив MLS исключён.
Move your data|Перенос данных
Export favorites, your comparison and your January deals. On the other device open Favorites, choose the file and confirm. Existing deals and comparisons are kept. The file stays on your device.|Сохрани избранное, сравнение и январские сделки. На другом устройстве открой «Избранное», выбери файл и подтверди перенос. Уже сохранённые сделки и сравнение останутся на месте. Файл обрабатывается на устройстве.
Save backup|Сохранить копию
Choose file|Выбрать файл
Add data|Добавить данные
Backup prepared|Копия готова
Browser storage unavailable|Хранилище браузера недоступно
Deals|Сделки
No new records|Нет новых записей
Invalid backup or unavailable storage|Проверь файл и доступ к хранилищу браузера
Data imported|Данные добавлены
Import failed. Check browser storage.|Не удалось перенести данные. Проверь хранилище браузера.
Rating basis|Основа оценки
All profiles|Все профили
Partial stats|По статистике
Limited evidence|Мало данных
Archive 2023/24|Архив 2023/24
Peer group|По аналогам
Peer group only|Только по аналогам
Estimated value|Оценка TL
Index breakdown|Расчёт индекса
Evidence used|Данные для расчёта
No verified playing time. Both figures are medians of 21 TL players with comparable roles, leagues and available ages. They are excluded from the individual ranking and accuracy test.|Нет подтверждённых минут. Показаны медианы индекса и стоимости 21 игрока со схожей ролью и уровнем лиги. При подборе учитываем возраст, если он известен. Эти цифры исключены из личного рейтинга и проверки точности.
Only 2023/24 is available. The estimate may be out of date.|Есть записи только за сезон 2023/24. Оценка может быть устаревшей.
Partial MLS season through 9 June 2026. Age and contract are unknown.|Неполный сезон MLS по 9 июня 2026 года. Возраст и срок контракта неизвестны.
The keeper adjustment uses a prior shot report.|Для поправки использованы архивные данные об игре вратаря на линии.
There is no complete shot-stopping report. Playing time and measured goalkeeper actions provide a rough estimate.|Нет полных данных об отражённых ударах. Оценка приблизительная, основана на игровом времени и доступных вратарских показателях.
Few minutes or few relevant events. Most of this estimate comes from playing time and comparable roles.|Мало минут или важных для позиции действий. Основной вклад в оценку дают игровое время и сравнение с футболистами той же роли.
Some role statistics are missing. Only recorded actions affect the adjustment.|Часть статистики отсутствует. В поправке учтены только зафиксированные действия по позиции.
Recorded minutes|Всего минут
Separate from the primary TL Index 3.1. The price applies TL Value 2.0 to this estimate.|Это дополнительный расчёт. По полученному индексу модель TL 2.0 оценивает стоимость игрока.
How estimates work|Как считаем оценки
Median of 31 similar players|Медиана 31 похожего игрока
After league adjustment|С поправкой на лигу
Archive goalkeeper adjustment|Поправка по архиву вратаря
Total impact of actions|Суммарный вклад действий
Weight relative to 61|Доля отклонения от 61
Estimated index|Расчётный индекс
See the data basis above. Market prices do not enter the index or the estimate.|Основа оценки показана в блоке выше. Рыночные цены не влияют на индекс и стоимость TL.
* Limited TL Index 3.1 evidence. ≈ marks a secondary estimate. Group figures are medians, excluded from ranking.|* Мало данных для индекса TL 3.1. Знак ≈ означает дополнительную оценку. Медианы группы не участвуют в личном рейтинге.
≈ marks a secondary estimate. For up to three club seasons we take the median TL Index of the 31 closest rated players by role, competition strength, minutes and regularity. Only the primary model supplies these neighbours. A lower league level reduces the part above 55.|Знаком ≈ отмечены дополнительные оценки. За три последних клубных сезона подбираем 31 игрока с индексом TL 3.1 по роли, силе лиги, минутам и регулярности. Берём медиану индексов. Если лига слабее, снижаем часть оценки выше 55.
Each available role metric is compared per 90 with at least 12 players with 450 measured minutes. The weights by season are 50%, 32% and 18%. Each difference is capped at 2.5 standard deviations and scaled by 11.25, role weight and minutes divided by minutes plus 450. A goalkeeper with a historical shot report uses it instead of repeated event adjustments.|Сравниваем показатели за 90 минут минимум с 12 игроками, у каждого от 450 минут наблюдений. Веса сезонов составляют 50%, 32% и 18%. Ограничиваем разницу 2,5 стандартными отклонениями. Умножаем её на 11,25, вес показателя для роли и долю минут по формуле минуты / (минуты + 450). При наличии архивной оценки игры вратаря на линии используем её без повторного учёта действий.
We move the result towards 61 by keeping the square root of minutes divided by 900, up to 100%. For 2023/24 alone we keep 45%. These are archive estimates. Missing age or contract has a neutral multiplier. Broad MLS positions use the average price base of the relevant roles.|Отклонение от 61 умножаем на корень из отношения минут к 900, максимум на 1. Для архива 2023/24 сохраняем 45% отклонения. Коэффициенты неизвестного возраста и контракта равны единице. Для общих позиций MLS берём среднюю базовую цену соответствующих ролей.
Without recorded minutes we display the median index and median TL price of 21 comparable players. These group values do not enter the ranking or the transfer test.|Если нет подтверждённых минут, выводим медианы индекса и цены TL для 21 похожего игрока. Они исключены из индивидуального рейтинга и проверки по трансферам.
Budget|Бюджет
Export results|Выгрузить
Max price|Бюджет, €
Invalid budget|Проверь сумму
Enter 0.8, 800k or 800000 for €800,000|Для €800 тыс. введи 0,8, 800к или 800000
0.8 / 800k|0,8 / 800к
No matching players|Нет подходящих игроков
Group medians only. No individual ratings.|Здесь только медианы группы. Индивидуальной оценки нет.
The budget applies to individual prices. Group medians are excluded.|Показываем индивидуальные оценки в рамках бюджета. Медианы исключены.
Latest prices · CSV|Цены TL · CSV
Forecast · CSV|Прогноз · CSV
Individual prices|Индивидуальные оценки
Forecast archive|Архив прогнозов
The list shows the latest TL prices. Filters refer to the frozen forecast.|В списке показаны новые цены TL. Фильтры относятся к прогнозу от 29 декабря.
Fee|Сумма сделки
Fee minus latest estimate|Разница с новой оценкой
Fee minus frozen forecast|Разница с прогнозом
Fee minus archived reference|Разница с ориентиром
Latest estimate|Новая оценка
Forecast · 29 Dec|Прогноз · 29 дек
Reference · 29 Dec|Ориентир · 29 дек
The accuracy test uses only the forecast saved on 29 December.|Для проверки точности используем только прогноз, сохранённый 29 декабря.
Only a reference was available on 29 December. This deal is excluded from the accuracy test.|29 декабря был только ориентир. Сделка не войдёт в проверку точности.
Fee without add-ons|Сумма без бонусов
Fee units|Единицы суммы
€k|тыс. €
€m|млн €
0.8m|0,8 млн

TL Value 2.0|Стоимость TL 2.0
Price breakdown|Расчёт цены
Price source|Источник цены
TL minus Transfermarkt|Разница с Transfermarkt
Input|Параметр
Subtotal|Итог шага
Elite premium|Надбавка за высокий индекс
Contract end|Конец контракта
Transfermarkt has zero weight in TL Value. The chart shows dated market observations.|Вес Transfermarkt в оценке TL равен 0%. На графике видны рыночные оценки по датам.
Under 2,700 recorded minutes, the model reduces the estimate to account for a small sample.|Если в расчёте меньше 2 700 минут, модель снижает оценку из-за малого объёма данных.
Contract length unknown. The contract factor is neutral.|Срок контракта неизвестен. Его коэффициент равен единице.
Displayed amounts and factors are rounded after calculation.|Суммы и коэффициенты округлены только для показа.
Valuation formula|Формула стоимости
TL Value multiplies the position base by league, club, performance, age, contract, minutes and elite factors. Transfermarkt prices are displayed separately and carry zero weight. There is no fixed price ceiling.|Модель умножает базовую цену позиции на коэффициенты лиги, клуба, индекса, возраста, контракта, сыгранных минут и надбавки за высокий индекс. Оценки Transfermarkt видны отдельно, их вес равен 0%. Верхнего лимита цены нет.
These coefficients are modelling assumptions. A transfer fee can differ. The January 2027 forecasts retain the original calculation from 29 December.|Коэффициенты выбраны для модели. Реальная сумма сделки может отличаться. Для прогноза на январь 2027 года сохранён исходный расчёт от 29 декабря.
Calculation details|Как устроена формула
Performance factor|Влияние индекса
For index I, the performance factor is (0.65 + (I / 55)^1.9) × min(1, (I / 80)⁴). The additional minutes factor is min(1, √(minutes / 2700)). Minutes cover the same seasons as the index.|Для индекса I коэффициент равен (0,65 + (I / 55)^1,9) × min(1, (I / 80)⁴). Для игрового времени используем min(1, √(минуты / 2700)). Учитываем те же сезоны, что и в индексе.
Outfield players gain a smooth premium from ×1 at index 80 to ×2.25 at 95. With t = (I − 80) / 15 limited to the interval from 0 to 1, the factor is 1 + 1.25 × t² × (3 − 2t). Goalkeepers use ×1.|У полевых игроков надбавка плавно растёт от ×1 при индексе 80 до ×2,25 при 95. Вычисляем t = (I − 80) / 15 и ограничиваем t диапазоном от 0 до 1. Множитель равен 1 + 1,25 × t² × (3 − 2t). Для вратарей он равен единице.
Position base in €m|Базовая цена позиции, млн евро
League multiplier|Коэффициент лиги
Club multiplier|Коэффициент клуба
Other leagues · ×1|Остальные лиги · ×1
elite|Элитный
strong|Сильный
upper|Выше среднего
standard|Базовый
Age and contract|Возраст и контракт
Factors change linearly between these points. Values outside the range use the nearest endpoint. Missing age or contract information has a neutral factor of 1. A contract with only a year is measured to 30 June.|Между указанными точками коэффициенты меняются линейно. Вне диапазона берём ближайшее крайнее значение. Если возраст или срок контракта неизвестен, соответствующий коэффициент равен единице. Если известен только год окончания контракта, используем 30 июня.
Outfield age|Возраст полевого игрока
Goalkeeper age|Возраст вратаря
Contract years left|Остаток контракта, лет
Dated market observations|Рыночные оценки по датам
Transfermarkt archive · dcaribou|Архив Transfermarkt · dcaribou
January forecast locked on 29 Dec 2026. It uses the previous valuation model.|Прогноз на январь зафиксирован 29 декабря 2026 года по прежней модели стоимости.
TL Index 3.1|Индекс TL 3.1
The index measures sporting performance on a common scale. A player’s name, salary and market price do not enter the score. An asterisk means limited evidence or an estimated role. Peer estimates stay outside the rankings.|Индекс оценивает игру на поле по общей шкале. Имя, зарплата и рыночная цена на балл не влияют. Звёздочка означает неполные данные или приблизительную позицию. Справочные оценки по похожим игрокам в рейтинг не входят.
Three seasons|Три сезона
The starting weights are 50% for 2026/27, 32% for 2025/26 and 18% for 2024/25. Calendar leagues use 2026, 2025 and 2024. Outfield weights are multiplied by the square root of the share of 1,200 minutes this season or 2,400 in a previous one, capped at 100%. We rescale the available seasons to 100%. Small samples and missing seasons pull the rating towards 61.|Базовые веса составляют 50% за 2026/27, 32% за 2025/26 и 18% за 2024/25. В лигах с календарным сезоном берём 2026, 2025 и 2024 годы. Для полевых игроков умножаем вес на квадратный корень из доли сыгранных минут от 1 200 в текущем сезоне и 2 400 в каждом предыдущем. Долю ограничиваем единицей. Веса доступных сезонов приводим к 100%. Если минут или сезонов мало, оценка смещается к 61.
Outfield players need at least 180 minutes with usable role data across the window. We use the minutes recorded for each metric. Missing statistics are left out. A small or incomplete sample can still produce a provisional index.|Полевому игроку нужно хотя бы 180 минут за все три сезона с доступными показателями по позиции. У каждой метрики свой объём наблюдений. Пропуски исключаем. На короткой или неполной выборке индекс будет предварительным.
Different roles, one scale|Разные позиции на общей шкале
Each season gets its own role grade before the seasons are combined. We compare rates per 90 against at least 12 players in the same role with 450 measured minutes per metric. With at least 15 players in the league we also use the local comparison. A small calendar group can use both calendars for the same period.|Сначала оцениваем каждый сезон отдельно. Сравниваем показатели за 90 минут с результатами минимум 12 игроков той же позиции, у каждого должно быть 450 минут по метрике. Если в лиге есть хотя бы 15 таких игроков, учитываем и сравнение внутри чемпионата. В маленьких группах допускаем сравнение соответствующих сезонов двух календарей.
Each season starts at 67 for average performance. A standard deviation is worth 11.25 points. Above 87 the curve gradually flattens towards 99. We average the season grades using their minute-adjusted weights, then subtract 22% of their weighted standard deviation. This limits the effect of one exceptional year.|Среднему результату по позиции соответствует 67. Одно стандартное отклонение даёт 11,25 балла. Выше 87 прирост плавно замедляется к 99. Берём среднее сезонных баллов с поправкой на минуты и вычитаем 22% их взвешенного стандартного отклонения. Это ограничивает влияние одного выдающегося сезона.
Centre-backs and defensive midfielders get limited credit for high action counts. Full-backs need both defensive and attacking contributions. The Champions League participation coefficient for centre-backs fell from 0.52 to 0.25. Forwards and attacking midfielders no longer receive this automatic credit for minutes. Their match actions still count.|У центральных защитников и опорников ограничиваем влияние большого количества оборонительных действий. Для крайних защитников учитываем баланс атаки и обороны. У центральных защитников коэффициент за участие в Лиге чемпионов снижен с 0,52 до 0,25. У центрфорвардов и атакующих полузащитников убрали надбавку за сам выход в ЛЧ. Игровые действия по-прежнему учитываются.
For centre-backs up to 35% of the points above 65 depend on the depth of the evidence. Depth combines minutes in each of the three seasons, capped at 1,200 per season, with the share of role metrics available, capped at 85%. Missing seasons reduce confidence. There are no position quotas.|У центральных защитников до 35% баллов выше 65 зависят от полноты наблюдений. Учитываем минуты в каждом из трёх сезонов до 1 200 минут за сезон и долю доступных показателей по позиции до 85%. При пропуске сезона уверенность в оценке снижается. Квот по позициям нет.
How centre-forwards are rated|Как оцениваем центрфорвардов
Two comparisons refine the role grade. First we measure sustained output across the three seasons. In each competition we multiply goals plus one third of assists by its strength factor, then divide the sum by measured minutes and multiply by 90. We use competition totals only when goals and assists cover the same minutes.|Балл по позиции уточняем в два этапа. Сначала оцениваем результативность за три сезона. В каждом турнире складываем голы с третью ассистов и умножаем на коэффициент турнира. Сумму делим на минуты и умножаем на 90. Берём только турниры с полным учётом голов и ассистов за одни и те же минуты.
Then we compare Champions League output separately. The same games also contribute to the overall record. This gives scoring in the Champions League extra weight. Both rates use the same reference distribution of centre-forwards with at least 1,800 minutes and the same grading curve.|Затем отдельно учитываем результативность в Лиге чемпионов. Эти матчи входят и в общую статистику, поэтому игра в ЛЧ получает дополнительный вес. Оба показателя сравниваем по одной шкале с результативностью центрфорвардов, набравших от 1 800 минут.
Each step moves the previous score towards the new grade by up to 30% of the difference. The weight grows from zero at 1,800 minutes to full at 3,600 overall, and from 450 to 2,160 in the Champions League. Full weight also requires at least 900 minutes in a second season overall or 450 in a second Champions League season. Limited samples reduce the weights. A single season produces no extra adjustment.|На каждом этапе меняем текущую оценку максимум на 30% разницы с новым баллом. Для общей результативности вес растёт от нуля при 1 800 минутах до максимума при 3 600. Для ЛЧ пороги составляют 450 и 2 160 минут. Для полного веса нужны также хотя бы 900 минут во втором по игровому времени сезоне или 450 минут во втором сезоне ЛЧ. Если данных за три сезона мало, вес дополнительно снижается. За один сезон дополнительной поправки нет.
The two comparisons only apply across multiple seasons. Without Champions League minutes, the second adjustment is zero. The January forecasts remain fixed as of 29 December 2026.|Обе поправки требуют данных за несколько сезонов. Без матчей в ЛЧ вторая поправка равна нулю. Прогнозы на январь остаются такими, какими были 29 декабря 2026 года.
Choose a season to see its statistics. Grade is the role score before adjustments. Logs count matched reports.|Нажми на сезон, чтобы открыть его статистику. Балл показан до поправок. В столбце «Игры» указано число сверенных протоколов.
One season alone does not qualify for either adjustment.|Обе поправки требуют данных хотя бы за два сезона.
Second season by minutes|Второй сезон по минутам
Scoring weights increase with minutes over at least two seasons.|Вес результативности зависит от минут минимум в двух сезонах.
min played|мин
Grade|Балл
Weighted season average|Средний балл по сезонам
Variation between seasons|Разброс по сезонам
Defensive sample depth|Полнота данных по защите
Scoring across seasons|Результативность за три сезона
Champions League scoring|Результативность в ЛЧ
Centre-forward output|Результативность форварда
Recorded tournaments|Учтённые турниры
Goals + one third of assists per 90, adjusted by competition. Champions League games also count in the three-season sample.|За 90 минут с учётом силы турнира берём голы плюс треть ассистов. Матчи ЛЧ входят и в общую выборку.
No eligible Champions League minutes. The second adjustment is skipped.|Нет подходящих минут в ЛЧ. Вторая поправка не применяется.
Centre-forwards in the reference group|Центрфорвардов в группе сравнения
Adjusted rate per 90|За 90 минут с поправкой
Team and player roles|Команда и роль
Rate per 90|За 90 минут
Output grade|Оценка за результативность
Weight in this step|Вес на этом этапе
Output comparison|Сравнение результативности
Average rate per 90|Среднее за 90 минут
Leagues and opponents|Лиги и соперники
The competition factor applies to the part of the role grade above 55. Competition factors are weighted by minutes within a season. We use 1.00 for the Champions League, 0.90 for the Europa League, 0.78 for the Conference League and 0.76 for remaining cup minutes. If no split is available we use the listed league. These are model assumptions.|Поправка на уровень турнира действует только на часть балла выше 55. Внутри сезона усредняем коэффициенты по минутам. Для Лиги чемпионов берём 1,00, Лиги Европы 0,90, Лиги конференций 0,78, остальных неразделённых минут 0,76. Если разбивки нет, берём лигу из профиля. Коэффициенты выбраны для этой версии модели.
A verified opponent can raise the factor by up to 0.07 for those minutes only. We use the five-year UEFA club coefficient dated 3 July 2026 for games on or after that date. Earlier games and unverified opponents receive only the tournament factor.|Если соперник подтверждён, коэффициент этих минут может вырасти максимум на 0,07. Берём пятилетний клубный коэффициент УЕФА от 3 июля 2026 года только для матчей начиная с этой даты. Для более ранних матчей и неизвестных соперников действует только коэффициент турнира.
In the role calculation, from six verified reports covering at least 75% of tournament minutes, each goal after the first in a match and each repeat assist count at 65%. With complete matching logs, the same rule applies above 11 recoveries, 4 interceptions, 10 clearances, 6 shots, 5 key passes, 6 tackles, 6 dribbles or 4 blocks in one game. The statistics tab keeps the original totals.|При оценке по позиции, если сверены хотя бы шесть матчей и 75% минут турнира, второй и последующие голы в одной игре учитываются на 65%. Для ассистов считаем отдельно по тому же правилу. При полном совпадении протоколов с итогами снижаем вес действий сверх порога за матч. Пороги составляют 11 подборов, 4 перехвата, 10 выносов, 6 ударов, 5 ключевых передач, 6 отборов, 6 обводок или 4 блока. В статистике остаются исходные числа.
Goalkeepers|Вратари
Keepers are compared within each domestic league and season. A metric needs at least 450 measured minutes and 12 peers. We use shot stopping (32%), high claims (16%), sweeping (10%), passing (20%), clean sheets (12%) and error control (10%). Only the English data supplies comparable claims, sweeping and passing.|Сравниваем вратарей внутри одного чемпионата и сезона. Для каждой метрики нужны минимум 450 минут и группа от 12 вратарей. Учитываем отражение ударов (32%), игру на выходах (16%), подстраховку (10%), передачи (20%), матчи на ноль (12%) и контроль ошибок (10%). Сопоставимые данные по выходам, подстраховке и передачам есть только в Англии.
We measure goals prevented per shot on target. The same 50%, 32% and 18% starting weights depend on shots faced up to 120 per season for shot stopping, and minutes up to 2,700 for other skills. Limited samples reduce confidence. The weighted total divided by 21 enters the common scale before the league adjustment. Season form is shown separately.|Считаем предотвращённые голы на удар в створ. Исходные веса 50%, 32% и 18% уточняем для каждой метрики. Для отражения ударов важен объём до 120 ударов в створ за сезон, для остальных навыков до 2 700 минут. При малом числе наблюдений снижаем уверенность. Взвешенную сумму делим на 21, переводим на общую шкалу и учитываем уровень лиги. Текущая форма показана отдельно.
A small comparison group uses the same position and period across both season calendars.|Для редких показателей сравниваем игроков той же позиции за соответствующий сезон в лигах с обоими календарями.
Discipline|Дисциплина
Logs|Игры
Faced|В створ
Prevented|Спасено
Weight|Вес
Factor|Коэф.
Season breakdown|Вклад сезонов
League factors|Коэффициенты лиг
Shots on target and goals prevented. Each skill is weighted by its own sample.|Удары в створ и предотвращённые голы. У каждого навыка свой объём данных.
Weight is the season share. Factor reflects competition strength. Logs count matched reports.|Вес показывает долю сезона, коэффициент отражает силу турниров. В столбце «Игры» указано число сверенных протоколов.
Rated opponents · games|Игр с оценкой соперника
UEFA minutes|Минут в еврокубках
Actions downweighted|Действий со сниженным весом
Strongest signals|Сильные показатели
Keeper score before league factor|Вратарская оценка до поправки
Role score across seasons|Оценка по позиции
Minutes and data coverage|Минуты и полнота данных
Attack and defence balance|Баланс атаки и обороны
Competition strength|Сила турниров
Opponent adjustment|Сила соперников
* Keeper ratings are provisional. Skill coverage varies by league.|* Индекс вратаря предварительный. Набор доступных показателей зависит от лиги.
Role weights|Веса показателей
Missing metrics reduce confidence. We use only measured minutes.|При пропусках снижаем уверенность в оценке. Для каждой метрики берём только минуты наблюдений.
Language|Язык
Main|Основное меню
Overview|Обзор
Home|Главная
Players|Игроки
Hidden Gems|Таланты
Gems|Таланты
Compare|Сравнить
Compare +|Сравнить +
Favorites|Избранное
Player or club|Игрок или клуб
Find a player or club|Найти игрока или клуб
Quick search|Быстрый поиск
Close search|Закрыть поиск
Loading scouting data…|Загружаем базу игроков…
Loading…|Загрузка…
Searching…|Поиск…
Search unavailable|Поиск недоступен
No matches|Ничего не найдено
Unable to load this view.|Не удалось загрузить страницу.
Back to overview|К обзору
Scouting overview|Обзор игроков
Player spotlight|Игрок дня
Player explorer|Рейтинг игроков
Explore profile|Открыть профиль
Market history|История стоимости
Market value by date|Рыночная стоимость по датам
Peak|Пик
Previous valuation|Предыдущая оценка
Next valuation|Следующая оценка
No dated valuations available for this player.|У игрока нет оценок с известной датой.
Top rated|Лидеры рейтинга
TL Index · highest first|Индекс TL по убыванию
Ages 16–23 · TL Index|16–23 года · Индекс TL
View all|Все игроки
January 2027|Январь 2027
Reference only · no TL forecast|Ориентир без прогноза TL
Pre-window forecast · 29 Dec 2026|Прогноз до открытия окна · 29 дек 2026
TL Index|Индекс TL
Model value|Оценка TL
Matches|Матчи
Minutes|Минуты
Appearances|Матчи
Value|Стоимость
Age|Возраст
Role|Позиция
League|Лига
Player|Игрок
Index|Индекс
Model|Оценка
Min|Мин
Save|Сохранить
Filters|Фильтры
Filter list|Поиск в списке
Name or club|Имя или клуб
All roles|Все позиции
All leagues|Все лиги
Max age|Возраст до
Max €m|До, млн €
Min minutes|Минут от
Any|Любые
Sort by|Сортировка
Reset|Сброс
Reverse order|Сменить порядок
Highest first|По убыванию
Lowest first|По возрастанию
Reverse order. Highest first|Сменить порядок. По убыванию
Reverse order. Lowest first|Сменить порядок. По возрастанию
Peer P|Перцентиль
Peer percentile|Перцентиль
Percentile among young players in the same role|Перцентиль среди молодых игроков той же позиции
Ages 16–23 · Peer P ranks players of similar age in the same role.|16–23 года · Перцентиль показывает место среди ровесников на той же позиции.
Peer median|Медиана группы
Peer index|Индекс группы
Peer value|Цена группы
Past GK form|Форма вратаря в архиве
GK archive|Архив вратаря
Archive value|Цена в архиве
Market archive|Архив цен
MLS regular season · through 9 June 2026|Регулярный сезон MLS по 9 июня 2026
Archived squad and statistics ·|Состав и статистика из архива ·
Browse archive|Смотреть архив
MLS · June archive|MLS · Июньский архив
MLS · June 2026|MLS · Июнь 2026
MLS · June 2026 archive|MLS · Архив за июнь 2026
MLS season archive|Архив сезона MLS
MLS through 9 June 2026. Assists count the final pass only. The club shown is the one recorded at that date.|MLS по 9 июня 2026. Ассистом считается последняя передача. Клуб указан на эту дату.
Previous page|Предыдущая страница
Next page|Следующая страница
Prev|Назад
Next|Далее
Back to filters|К фильтрам
Back to top|Наверх
Catalog unavailable|База игроков недоступна
No matching players. Try a wider range.|Никого не нашли. Попробуй изменить фильтры.
Insufficient evidence|Недостаточно данных
Model index|Индекс модели
Provisional index|Предварительный индекс
Measured index|Расчётный индекс
Toggle favorites|Добавить в избранное или убрать
* Preliminary rating · limited data or estimated role. Goalkeeper ratings use a separate experimental model. A dash means insufficient data. Open a profile for market or peer references.|* Предварительная оценка. Мало данных или позиция определена приблизительно. Для вратарей используется отдельная экспериментальная модель. Прочерк означает нехватку данных. Ориентиры по цене и похожим игрокам есть в профиле.
How ratings work|Как считаются рейтинги
Model, sources & privacy|Методика, источники и данные
Model, sources & privacy ↗|Методика, источники и данные ↗
All ratings|Все рейтинги
Reopen profile|Вернуться в профиль
Collapse stats|Свернуть статистику
Show stats|Показать статистику
Back to Overview|К обзору
Back to Player explorer|К рейтингу
Back to Hidden Gems|К талантам
Back to Compare|К сравнению
Back to Favorites|В избранное
Back to January 2027|К трансферам
Back to About the data|К методике
Player photo|Фото игрока
Auto|Авто
Offline|На устройстве
Club|Клуб
PL online|АПЛ онлайн
Initials|Инициалы
No image available yet|Фото пока нет
Photo preference saved|Настройка фото сохранена
Photo changed for this session|Фото изменено до закрытия страницы
Local portrait|Локальное фото
Club portrait|Фото клуба
Archive · face only|Архив · только лицо
Performance|Статистика
Season|Сезон
Competition|Турнир
All competitions|Все турниры
Curated archive · separate|Отдельный архив
No aggregate for this season. Select a competition.|Нет итога за сезон. Выбери турнир.
Starting XI|В старте
Competition totals|Итоги турниров
Sofascore archive|Архив Sofascore
Official club report|Отчёт клуба
Combined sources|Несколько источников
Transfermarkt archive|Архив Transfermarkt
Complete|Полные данные
Limited coverage|Ограниченные данные
Partial coverage|Частичные данные
Season aggregate|Итого за сезон
Additional league statistics|Дополнительная статистика лиги
Reconstructed from the listed competitions with recorded minutes. Missing matches or metrics are excluded.|Сумма по турнирам с известным игровым временем. Пропущенные матчи и показатели исключены.
G|Г
A|А
How to read these totals|Как читать таблицу
xG measures the quality of shots. xA measures the chance that a pass leads to a goal. A key pass creates a shot. Starting XI counts games the player began on the pitch.|xG показывает качество ударов, xA оценивает вероятность гола после передачи. Ключевой пас приводит к удару. «В старте» означает число матчей в стартовом составе.
Metric|Показатель
Total|Всего
Covered min|Мин. учёта
Per 90|За 90
Goals|Голы
Assists|Ассисты
Shots|Удары
Shots on target|В створ
Key passes|Ключевые передачи
Passes|Передачи
Touches|Касания
Progressive carries|Продвижения с мячом
Progressive passes|Продвигающие передачи
Dribbles|Обводки
Tackles|Отборы
Interceptions|Перехваты
Recoveries|Подборы
Clearances|Выносы
Blocks|Блоки
Saves|Сейвы
Clean sheets|Матчи на ноль
Goals conceded|Пропущено
Goals prevented|Предотвращённые голы
High claims|Выходы на навесы
Runs out|Выходы из ворот
Errors to goal|Ошибки, приведшие к голу
Yellow cards|Жёлтые карточки
Red cards|Красные карточки
National team · archived matches only.|Сборная · Только матчи из архива.
Only recorded matches are included. Some cup appearances may be missing.|Учтены только известные матчи. Данные по кубкам могут быть неполными.
FBref match log|Матчи на FBref
Minutes provided by FBref|Игровое время по FBref
PitchAPI · individual reports only. Season totals can include more games. An unknown opponent is shown by date and competition.|PitchAPI · Здесь только матчи с отчётами. В итогах сезона игр может быть больше. Если соперник неизвестен, указаны дата и турнир.
Match|Матч
Role benchmarks|Сравнение по позиции
Compare with|С кем сравнить
Benchmark group|Группа сравнения
June snapshot only. Players are grouped by broad position.|Данные за июнь. Игроки сгруппированы по линиям.
Domestic leagues in England, Spain, Germany, Italy and France. Providers can differ.|Чемпионаты Англии, Испании, Германии, Италии и Франции. Источники могут отличаться.
Domestic league only.|Только матчи чемпионата.
Players in this competition, across all clubs.|Игроки всех клубов этого турнира.
Metric · rank|Показатель · место
Percentile|Перцентиль
League benchmarks on this page cover the current season. Pick a group above to view those results.|Сравнение доступно за текущий сезон. Выбери группу выше.
No like-for-like group for that selection. Showing the labelled current group.|Для выбранных матчей нет сопоставимой группы. Показана указанная группа текущего сезона.
Statistical Twins|Похожие игроки
No supported domestic league record for this season.|Нет подходящих данных чемпионата за этот сезон.
Fewer than 450 minutes recorded in the domestic league.|В чемпионате сыграно меньше 450 учтённых минут.
The league feed lacks comparable individual event data.|В лиге нет сопоставимых данных по действиям игроков.
Too few comparable players share six measured metrics.|Недостаточно игроков с шестью общими показателями.
Requires 450 league minutes, six shared metrics and 12 other players in the same role and source.|Нужно 450 минут в лиге, шесть общих показателей и ещё 12 игроков той же позиции из одного источника.
Style similarity · 100% indicates matching statistical profiles.|Сходство стилей · 100% означает полное совпадение по выбранным показателям.
Metrics behind the match|Какие показатели совпадают
We compare percentile ranks within the same role. Closer values produce a higher similarity percentage. Overall ratings may differ.|Сравниваем перцентили игроков одной позиции. Чем ближе значения, тем выше сходство. Общие рейтинги могут различаться.
36-month role score|Оценка по позиции за 36 месяцев
League and UEFA adjustment|Поправка на лигу и еврокубки
Recent minutes adjustment|Поправка на игровое время
League form|Форма в чемпионате
TL Index · rounded|Индекс TL с округлением
Rating method|Формула рейтинга
Club seasons|Клубные сезоны
National team|Сборная
Recorded matches · some seasons are partial|Учтённые матчи · По части сезонов данные неполные
Evidence|Обоснование оценки
Partial season. The archive has no verified contract, valuation or multi-season TL Index.|Неполный сезон. В архиве нет подтверждённого контракта, оценки стоимости или индекса TL за несколько сезонов.
Current shot data is insufficient for a TL goalkeeper rating.|Данных об ударах пока мало для оценки вратаря по модели TL.
Missing role metrics or minutes for an individual TL forecast.|Недостаточно показателей по позиции или игрового времени для прогноза TL.
Peer references use the median of 21 comparable players. The index and price shown as peer values describe that group. They stay outside the TL rankings and accuracy checks.|Индекс и цена группы равны медиане для 21 похожего игрока. Эти ориентиры исключены из рейтинга и проверки точности TL.
No verified appearances in this snapshot. The absence of match records does not establish zero minutes.|В этой версии базы нет подтверждённых матчей. Точное игровое время неизвестно.
Verified transfers|Подтверждённые переходы
Club announcement|Объявление клуба
Shot stopping|Отражение ударов
Sweeping|Подстраховка
Passing|Пас
Error control|Надёжность
Shots faced¹|Удары в створ¹
Sweeper actions|Игра на выходах
Pass accuracy²|Точность паса²
Errors to goals|Ошибки с голом
League seasons|Сезоны в лиге
Goalkeeping|Игра в воротах
Form / 100|Форма / 100
Save rate|Процент сейвов
Form covers one league season. TL Index uses up to three.|Форма учитывает один сезон чемпионата, индекс TL до трёх сезонов.
Goals prevented compare shot quality with goals conceded. A positive value means fewer goals conceded than expected.|Предотвращённые голы показывают разницу между ожидаемыми и пропущенными мячами. Плюс означает, что вратарь пропустил меньше ожидаемого.
Weighted performance|Взвешенный результат
View calculation & sources|Расчёт и источники
Goalkeepers|Вратари
Overall|Общий итог
Seasons|Сезоны
Keeper rank|Место вратаря
Weighted total|Взвешенный итог
Season form|Форма в сезоне
Event minutes|Минуты с данными
Each row has its own scale. The larger value fills the bar. Half its value fills half the bar. Missing data (—) hides both bars. A zero is a measured result.|У каждой строки своя шкала. Большее значение занимает всю полосу. Если второй показатель вдвое меньше, его полоса вдвое короче. При пропуске данных обе полосы скрыты. Ноль означает измеренный результат.
Head to head|Сравнение показателей
Compare by competition|Сравнение по турнирам
All recorded matches|Все учтённые матчи
Rates use measured minutes for each metric. Index and value cover the full profile.|Для каждого показателя учтены минуты наблюдения. Индекс и цена рассчитаны по всему профилю.
Partial periods|Неполные периоды
Current season|Текущий сезон
No data|Нет данных
Compare players|Сравнение игроков
Add a player|Добавить игрока
Search for a player to add…|Найди игрока для сравнения
Remove|Убрать
Add|Добавить
＋ Add first player|＋ Первый игрок
＋ Add second player|＋ Второй игрок
Select two profiles to compare their current season rates.|Выбери двух игроков для сравнения статистики за текущий сезон.
Use ☆ to save players on this device.|Нажми ☆, чтобы сохранить игрока на этом устройстве.
Explore players|Перейти к игрокам
Added to favorites|Добавлен в избранное
Removed from favorites|Убран из избранного
Already selected|Уже выбран
Remove a player to change this comparison|Убери одного из игроков для замены
Changes available for this session only|Изменения сохранятся до закрытия страницы
Saved IDs cleared|Сохранённые игроки удалены
Load external player photos|Загружать фото игроков из интернета
Local portraits stay available offline.|Встроенные фото доступны без интернета.
Clear saved IDs|Очистить избранное и сравнение
About the data|О данных
TransferLab Index|Индекс TransferLab
League strength and minutes|Сила лиги и игровое время
Current attacking form|Текущая форма нападающих
What counts|Что входит в оценку
Coverage|Полнота данных
From performance to TL Index|Расчёт индекса TL
Keeper sources|Источники данных о вратарях
Transfer window|Трансферное окно
Historical league coverage|История чемпионатов
Valuation|Стоимость
MLS archive|Архив MLS
June archive|Июньский архив
Scouting|Скаутинг
Sources & privacy|Источники и конфиденциальность
Wikidata register|Реестр Wikidata
`)
 const en=pairs(`
Трансферное окно|Transfer window
Сравнить с трансфером|Compare with transfer
Январь 2027|January 2027
Подтверждённая сумма|Confirmed fee
По сообщениям СМИ|Reported fee
Свободный агент|Free agent
Аренда|Loan
Сумма не раскрыта|Undisclosed fee
Модель TL|TL model
Архив рынка|Market archive
Медиана группы|Peer median
Индекс группы|Peer index
Вратарь · архив|Goalkeeper · archive
Нет минут за текущий сезон|No minutes this season
Предварительная оценка|Provisional estimate
Основная оценка|Standard estimate
Только ориентир|Reference only
Без сравнения|No comparison
Предварительно|Provisional
Из прошлых сезонов|Previous seasons
Хранилище браузера недоступно. Сохранение может не работать.|Browser storage is unavailable. Changes might not be saved.
Скачать базу · CSV|Download data · CSV
Оценки зафиксированы 29 декабря 2026 года. Данные сборки от 28 декабря. Составы и статистика могут быть старше.|Estimates frozen on 29 December 2026 using the 28 December build. Squads and statistics may be older.
Оценка TransferLab|TransferLab estimate
Цена из архива|Archived price
Только по аналогам|Peer reference only
Фильтр по качеству данных|Filter by data quality
Выбрать игрока|Choose a player
Фамилия или клуб|Player or club
Поиск игрока|Find a player
Тип оценки|Estimate type
Все оценки|All estimates
Основные|Standard
Предварительные|Provisional
Без минут в сезоне|No minutes this season
Прошлые сезоны|Previous seasons
По аналогам|Peers
Избранное|Favorites
Назад|Prev
Далее|Next
Сравнение с суммой сделки|Compare against transfer fee
Выбери игрока, чтобы проверить сумму. Цена фиксируется до сделки и сохраняется при изменении данных профиля.|Choose a player to check a fee. The pre-transfer estimate stays fixed even when the profile changes.
В расчёт точности входят постоянные переходы с подтверждённой фиксированной суммой, известной после 29 декабря. Введи дату первой публичной информации о сделке.|Only permanent moves with confirmed fixed fees disclosed after 29 December count towards accuracy. Enter the date the move was first made public.
Для игрока из архива видна последняя доступная цена. При нехватке данных показывается медиана 21 похожего игрока. Обе категории исключены из проверки точности.|Archived profiles show the last known price. If data is insufficient, we use the median of 21 similar players. Both are excluded from accuracy checks.
Как считаются оценки|How estimates work
Выгрузить сделки|Export deals
Источник|Source
В зачёте|Included
Вне зачёта|Excluded
Сделки вводятся вручную и хранятся только в этом браузере. Суммы в евро без бонусов. Разница равна сумме сделки за вычетом оценки. Процент рассчитан от оценки.|Deals are recorded manually and kept in this browser. Fees are in euros excluding bonuses. The gap is the fee minus the estimate, expressed as a percentage of the estimate.
Нет совпадений|No matches
Укажи сумму в миллионах евро|Enter the fee in millions of euros
Вне расчёта точности|Excluded from accuracy checks
Проверь клуб, дату, сумму и HTTPS-ссылку на источник.|Check the club, date, fee and HTTPS source link.
Не удалось сохранить. Проверь настройки хранилища браузера.|Unable to save. Check browser storage settings.
Журнал обновлён|Deal log updated
Подтвердить удаление|Confirm deletion
Профиль|Profile
Сумма без бонусов, млн €|Fixed fee, €m
Тип сделки|Transfer type
Новый клуб|New club
Первая публикация|First public report
Источник суммы|Fee source
Обновить|Update
Сохранить сделку|Save deal
Удалить|Delete
Плюс означает, что сделка дороже оценки. Сообщения СМИ, аренды, бесплатные переходы, закрытые суммы и ранние объявления остаются вне зачёта.|A plus sign means the fee exceeds the estimate. Reports, loans, free transfers, undisclosed fees and early announcements are excluded.
0,00|0.00
`)
 const competitions=pairs(`
Premier League|АПЛ
EFL Championship|Чемпионшип
2. Bundesliga|Вторая Бундеслига
La Liga|Ла Лига
Süper Lig|Суперлига Турции
Serie A|Серия А
Bundesliga|Бундеслига
Scottish Premiership|Премьер-лига Шотландии
Eredivisie|Эредивизи
Primeira Liga|Примейра
Ligue 1|Лига 1
Saudi Pro League|Про-лига Саудовской Аравии
Greek Super League|Суперлига Греции
Belgian Pro League|Про-лига Бельгии
Segunda División|Сегунда
Brasileirão|Чемпионат Бразилии
Ligue 2|Лига 2
Croatian HNL|Чемпионат Хорватии
Argentine Primera División|Примера Аргентины
Liga MX|Лига МХ
Serie B|Серия B
Ukrainian Premier League|УПЛ
Danish Superliga|Суперлига Дании
Allsvenskan|Алльсвенскан
Austrian 2. Liga|Вторая лига Австрии
Austrian Bundesliga|Бундеслига Австрии
Russian Premier League|РПЛ
Swiss Super League|Суперлига Швейцарии
Czech First League|Первая лига Чехии
Romanian SuperLiga|Суперлига Румынии
Ekstraklasa|Экстракласса
Eliteserien|Элитсерия
A-League Men|А-Лига
Serbian SuperLiga|Суперлига Сербии
J1 League|Джей-лига
K League 1|К-лига 1
Top 5 leagues|Топ-5 лиг
FIFA World Cup|Чемпионат мира
EFL Cup|Кубок лиги
FA Cup|Кубок Англии
FA Community Shield|Суперкубок Англии
UEFA Champions League|Лига чемпионов
UEFA Europa League|Лига Европы
UEFA Conference League|Лига конференций
Champions League|Лига чемпионов
Europa League|Лига Европы
Conference League|Лига конференций
FIFA Club World Cup|Клубный чемпионат мира
DFB-Pokal|Кубок Германии
`)
 for(const [key,label] of competitions)ru.set(key,label)
 const prose=pairs(`
English shot|Данные об ударах в Англии до 15-го тура предоставляет
for non-commercial|для некоммерческого использования. Дополнительная статистика взята из
provides error|даёт число ошибок по обеим лигам и итоги по Испании. Предотвращённые голы в Испании взяты из
. The Spanish|. Данные Испании за 2024/25, 2025/26 и часть 2026/27 проверены 22 декабря. Ещё три лиги проверены 26 декабря. Оставляем записи с одинаковым числом пропущенных голов на StatMuse и FotMob. Ссылки есть в профиле. Время обновления может различаться.
keeps the 29|хранит оценки за 29 декабря. Модель экспериментальная и может опираться на прошлые сезоны. На реальную сумму влияют контракт, сроки и бонусы. Вводи фиксированную сумму в евро. Средняя абсолютная ошибка учитывает только подтверждённые выкупы с источником, впервые объявленные после даты оценки. Слухи и ориентиры исключены.
In the December forecast archive, profiles without|В декабрьском архиве прогнозов при отсутствии личной оценки, показываем последнюю известную рыночную цену с датой или медиану цен 21 похожего игрока. Индекс группы равен медиане индексов TL 21 игрока. Среди игроков одной линии учитываем силу турнира, лигу, позицию, известные возраст и минуты. Архивная оценка вратаря требует трёх доступных компонентов и 450 минут в сезоне 2025/26.
For 2024/25|Для сезонов 2024/25 и 2025/26
Sofascore records|данные Sofascore из базы пяти лиг
use a matching|сверяются по ID и году рождения. При одном клубе проверяем голы и расхождение по играм в пределах одного матча. Дополняем отсутствующие показатели с их собственным временем наблюдения. Итоги и количество матчей остаются прежними. Отдельная запись доступна в выборе турнира.
Current data may|Статистика может быть неполной. Для каждого показателя учитываем минуты наблюдения. В итог сезона включены проверенные матчи Кубка лиги и Суперкубка Англии. Матчи смотри в «Статистике». Расширенные показатели сохраняют свои минуты. Данные турниров входят в общий итог, не прибавляй их повторно. В календарных лигах указан 2026 год, в остальных 2026/27. Указанный клуб не подтверждает действующую регистрацию.
The|Раздел
covers the 2026|включает регулярный сезон 2026 по 9 июня. Данные MLS и Opta предоставляет
Leomgama|учебная база Leomgama
. Assists are|. Учитывается последняя голевая передача. Возможные дубли исключены. В архиве отдельная группа сравнения. FW, MF и DF обозначают нападающих, полузащитников и защитников. Архив не влияет на действующие рейтинги.
Hidden Gems uses|В «Талантах» показаны игроки 16–23 лет. Перцентиль считается среди игроков с надёжными данными до 25 лет той же позиции с разницей в возрасте до четырёх лет. По умолчанию выше больший индекс TL, затем учитываются минуты, имя и ID. Сортировка по перцентилю показывает лучших относительно сверстников. Для похожих игроков используются тот же источник данных лиги и та же позиция. Для PL Catalogue берём общую версию до обновлений матчей. Малые выборки могут включать оба формата сезона. Сходство равно 100 × (1 − среднеквадратическая разница перцентилей в долях). Это сравнение стилей игры.
Research snapshot|Использованы PitchAPI, PL Catalogue, American Soccer Analysis и архив Transfermarkt от dcaribou. Разрешения на коммерческое использование не подтверждены. При загрузке внешних фото IP-адрес и ID снимка могут передаваться Premier League, FotMob, ESPN, Sofascore, PitchAPI, Wikimedia или клубам Liverpool, PSG, Bayern и Real Madrid. Для известных переходов на устаревших снимках показываем лицо. Дата фото может отличаться от даты состава. Адрес страницы не передаётся. Связи ID игроков взяты из открытого источника CC0
. Credits for|. Авторы локальных снимков и фото Commons указаны в профилях. Избранное, сравнение, язык и настройки фото хранятся в браузере.
`)
 const months=pairs('Jan|янв\nFeb|фев\nMar|мар\nApr|апр\nMay|мая\nJun|июн\nJune|июня\nJul|июл\nAug|авг\nSep|сен\nSept|сен\nOct|окт\nNov|ноя\nDec|дек')
 const plural=(v,one,few,many)=>{
   const n=Number(v.replaceAll(',',''))%100
   return n>=11&&n<=14?many:n%10===1?one:n%10>=2&&n%10<=4?few:many
 }
 const date=s=>s.replace(/\b([A-Z][a-z]{2,3}) (?=20\d\d\b)/g,(m,k)=>months.has(k)?months.get(k)+' ':m)
 const norm=s=>s.replace(/(\d),(\d{3})\b/g,'$1\u202f$2')
   .replace(/(\d+)\.(\d+)%/g,'$1,$2%')
   .replace(/€(\d+(?:\.\d+)?)k\b/g,(_,v)=>'€'+v.replace('.',',')+'\u202fтыс.')
   .replace(/€(\d+(?:\.\d+)?)m\b/g,(_,v)=>'€'+v.replace(/\.0$/,'').replace('.',',')+'\u202fмлн')
 const replacements=[
  [/PitchAPI: current domestic match team/g,'PitchAPI, клуб в чемпионате'],
  [/FPL registry/g,'Реестр FPL'],[/transfermarkt archived 2026/gi,'Архив Transfermarkt за 2026 год'],
  [/FBref 2025\/26 verified archive/g,'Проверенный архив FBref 2025/26'],
  [/Roster snapshot (.+?) \(unverified position\)/,'Состав на $1 (позиция не подтверждена)'],
  [/illustrative roster/gi,'Пример состава'],[/2025\/26 historical seed; current club unverified/,'Архив 2025/26, клуб не подтверждён'],
  [/^Joint #(\d+)$/,'Делит #$1'],
  [/^TransferLab\s+\/\s+Football scouting$/,'TransferLab  /  Скаутинг'],
  [/PC \+ Android · ZIP · (\d+) MB/,'ПК + Android · ZIP · $1 МБ'],
  [/Download offline site for desktop and Android, ZIP, (\d+) megabytes/,'Скачать сайт для ПК и Android, ZIP, $1 МБ'],
  [/^All ([\d,]+) players$/,'Все игроки · $1'],
  [/^([\d,]+) individual prices$/,'Индивидуальных оценок · $1'],
  [/^([\d,]+) forecasts ·/,'Прогнозов · $1 ·'],
  [/^MLS archive ·/,'Архив MLS ·'],
  [/(\d+) (?:yrs|years)\b/g,(_,n)=>n+' '+plural(n,'год','года','лет')],
  [/([\d,]+) leagues\b/g,(_,n)=>n+' '+plural(n,'лига','лиги','лиг')],
  [/^Age ≤/,'Возраст ≤'],[/^Clear /,'Убрать '],
  [/^(\d+) G · (\d+) A$/,'$1 Г · $2 А'],[/(\d+) min\b/g,'$1 мин'],[/(\d+) G\b/g,'$1 Г'],[/(\d+) A\b/g,'$1 А'],
  [/^World Cup /,'ЧМ '],[/Start$/,'В старте'],[/Sub$/,'На замену'],
  [/^Match log · (\d+) reports/,'Матчи · Отчётов $1'],[/ · (\d+) matches$/,' · Матчей $1'],
  [/^Separate league record · (.+)\. This is another view.*$/,'Отдельная запись чемпионата · $1. Матчи уже входят в сезонный итог.'],
  [/^Previously missing metrics .*? own minutes\. /,'Данные из архива имеют своё время наблюдения. '],
  [/^The goalkeeper report above .*?\(([\d,]+) minutes\).*$/,'В отчёте вратаря учтено $1 мин чемпионата. Здесь показаны выбранные матчи. Минуты могут пересекаться.'],
  [/^Started (\d+) of (\d+) games\. (\d+) substitute appearances\. /,'В старте $1 из $2, на замену $3. '],
  [/Covered minutes count only games.*$/,'Минуты учёта включают только матчи с замерами. За 90 минут = итог × 90 / минуты учёта. Прочерк означает пропуск данных.'],
  [/^Recorded club games for players in (.+)\. Competition coverage varies\./,'Учтённые матчи игроков лиги $1. Данные по турнирам могут быть неполными.'],
  [/^Joint /,'Делит '],[/^#(\d+) of /,'#$1 из '],[/^Делит #(\d+) of /,'Делит #$1 из '],
  [/^of ([\d,]+) players$/,'из $1 игроков'],[/ is the percentile for this metric\./,' · Перцентиль по этому показателю.'],
  [/^([\d,]+) measured minutes · (\d+) below · (\d+) above(?: · (\d+) tied)?\. (P\d+) uses .*$/,(_,m,a,b,t,p)=>m+' мин учёта · Ниже '+a+', выше '+b+(t?', с тем же результатом '+t:'')+'. '+p+' учитывает середину группы с одинаковым результатом.'],
  [/^Tap any row for sample size .*?same role\. /,'Нажми строку для просмотра минут и размера выборки. Чем длиннее полоса, тем больше действий за 90 минут. Для рейтинга нужно 12 игроков одной позиции. '],
  [/Multiple sources/,'Несколько источников'],[/ · current 2026 and 2026\/27 campaigns/,' · Сезоны 2026 и 2026/27'],
  [/ · (\d+) shared metrics per 90/,' · Общих показателей за 90 минут · $1'],
  [/^Why (.*)\?/,'Почему $1?'],[/^\* Preliminary rating/,'* Предварительная оценка'],
  [/limited recent minutes/,'мало минут в сезоне'],[/short three-season sample/,'мало данных за три сезона'],
  [/limited advanced data/,'мало расширенных данных'],[/partial role statistics/,'неполная статистика по позиции'],
  [/role estimated from broad position/,'позиция определена приблизительно'],
  [/^(\d+) goals \+ (\d+) assists in (.+?) league minutes\. (.+?) contributions per 90/,'Голы $1 + ассисты $2 за $3 мин чемпионата. Голевых действий за 90 минут · $4'],
  [/ xG \+ xA per 90/,' xG + xA за 90 минут'],
  [/^In (.+?) individual league reports, (.+?) scored or assisted in (\d+) games\. (\d+) additional .*$/,'Из $1 матчей чемпионата $2 отметился голом или пасом в $3. Повторных действий с половинным весом · $4.'],
  [/^Adjusted output (.+?) · reference (.+?)\. Only the points .*$/,'После поправки $1 · Ориентир $2. Влияет только на баллы выше 80.'],
  [/^Competition factor · (.+?)\. Current sample · (.+?) league minutes and (.+?) in UEFA competitions\./,'Сила турниров · $1. В чемпионате $2 мин, в еврокубках $3 мин.'],
  [/^Measured index/,'Расчётный индекс'],[/^Provisional index/,'Предварительный индекс'],
  [/^Provisional goalkeeper index · (.+?) (.+?) minutes ·/,'Предварительный индекс вратаря · $1 мин в $2 ·'],
  [/ metric coverage/,' показателей доступно'],[/ minutes in the rating/,' мин в расчёте индекса'],
  [/^Archive goalkeeper grade · (.+?) minutes .*? (\d+) keepers in the latest league comparison\./,'Архивная оценка вратаря · $1 мин за два полных сезона. Учтены предотвращённые голы на удар, ошибки и матчи на ноль. В группе $2 вратарей.'],
  [/^· Scouting percentile among (.+?) young players in the same role\./,'· Перцентиль среди молодых игроков на этой позиции. Размер группы · $1.'],
  [/^A higher percentile means a stronger position within this group\./,'Чем больше перцентиль, тем выше место в группе.'],
  [/The separate TL Index is (\d+) out of 100\./,'Индекс TL · $1 из 100.'],
  [/^Club ·/,'Клуб ·'],[/^Contract ·/,'Контракт ·'],
  [/^Recent club evidence/,'Клуб недавно подтверждён'],[/^Unconfirmed/,'Клуб не подтверждён'],[/^Free agent/,'Свободный агент'],[/^Retired/,'Завершил карьеру'],
  [/Club in June 2026/,'Клуб в июне 2026'],[/ cm\b/,' см'],[/right foot/i,'правая нога'],[/left foot/i,'левая нога'],[/both foot/i,'обе ноги'],
  [/^Portrait ·/,'Фото ·'],[/^Fallback ·/,'Запасное фото ·'],[/ · official club photo/,' · Официальное фото клуба'],[/ · kit may vary/,' · Форма может отличаться'],
  [/ · Sofa archive/,' · Архив Sofascore'],[/^Partial coverage ·/,'Частичные данные ·'],
  [/ only · 450\+ minutes per season/,' · От 450 мин за сезон'],
  [/^¹ Saves plus goals conceded\./,'¹ Сейвы плюс пропущенные мячи.'],[/^¹ On target, excluding own goals\./,'¹ В створ без автоголов.'],
  [/² Match percentages weighted by minutes\. A dash marks missing or insufficient data\./,'² Проценты взвешены по минутам. Прочерк означает нехватку данных.'],
  [/ event minutes and (.+?) FPL minutes\. The sources differ by one minute\./,' мин по событиям, $1 мин по FPL. Источники расходятся на одну минуту.'],
  [/(\d+) seasons?\b/g,(_,n)=>n+' '+plural(n,'сезон','сезона','сезонов')],
  [/(\d+) saves · (\d+) conceded/,'Сейвы $1 · Пропущено $2'],[/ xG on target/,' xG в створ'],
  [/^(.+?) goals prevented · (\d+) clean sheets in (\d+) games/,'Предотвращено $1 · Сухих матчей $2 из $3'],
  [/^Keeper rank · #(\d+) of (\d+)/,'Место вратаря · #$1 из $2'],
  [/^This rank places the keeper above roughly (\d+)%.*$/,'Результат выше, чем примерно у $1% вратарей группы. Место определяется по индексу с учётом силы лиги до округления.'],
  [/Only one season qualifies\./,'Подходит только один сезон.'],[/High claims, sweeping and passing lack comparable coverage\./,'Для выходов, подстраховки и паса нет сопоставимых данных.'],
  [/Pass accuracy is unavailable for (.+?)\./,'Нет точности паса за $1.'],[/Missing data reduces the weight of the evidence\./,'Пропуски данных снижают вес показателей.'],
  [/^Season form \((.+?)\) tracks .*$/,'Форма ($1) учитывает удары и матчи на ноль за сезон. Для индекса и цены используется до трёх сезонов.'],
  [/Up to three seasons · Provisional ratings/,'До трёх сезонов · Предварительные оценки'],
  [/^We rank (\d+) keepers by the unrounded.*$/,'В рейтинге $1 вратарей. Место определяется по индексу до округления с учётом силы лиги. Прочерк означает нехватку данных.'],
  [/^(.+) vs (.+) · Same role$/,'$1 и $2 · Одна позиция'],[/^(.+) vs (.+) · Different roles$/,'$1 и $2 · Разные позиции'],
  [/^([\d,.]+) in ([\d,]+) мин/,'$1 за $2 мин'],[/ · minutes missing/,' · нет минут'],
  [/([\d,]+) players\b/g,(_,n)=>n+' '+plural(n,'игрок','игрока','игроков')]
 ]
 const leaguePattern=new RegExp('\\b('+[...competitions.keys()].sort((a,b)=>b.length-a.length).map(v=>v.replaceAll('.','\\.')).join('|')+')\\b','g')
 function english(s){
   if(en.has(s))return en.get(s)
   if(!/[а-яё]/i.test(s))return s
   return s.replace(/^Мои сделки · /,'My deals · ').replace(/^В зачёте /,'Included ')
     .replace(/^Из них с основной оценкой · /,'With a standard estimate · ')
     .replace('Средняя абсолютная ошибка','Mean absolute error')
     .split(' · ').map(x=>en.get(x)||(x==='вне зачёта'?'excluded':x)).join(' · ')
 }
 function russian(s,info){
   if(ru.has(s))return ru.get(s)
   if(info){
     for(const [prefix,v] of prose)if(s===prefix||prefix!=='The'&&s.startsWith(prefix))return v
   }
   if(!/[A-Za-z]/.test(s))return norm(s)
   if(s==='Jun 2026')return 'Июн 2026'
   if(s==='World Cup 2026')return 'ЧМ 2026'
   const metric=s.match(/^(.+?) (\/ ?90|[↑↓])$/)
   if(metric&&ru.has(metric[1]))return ru.get(metric[1])+' '+metric[2]
   const scope=s.match(/^(.*\.) (\d+)\+ measured minutes per metric\.$/)
   if(scope)return russian(scope[1])+' От '+scope[2]+' минут наблюдения по каждому показателю.'
   if(s.endsWith(' percentile'))return 'Перцентиль · '+russian(s.slice(0,-11))
   const text=date(s)
   let result=text
   for(const [re,value] of replacements)result=result.replace(re,value)
   result=result.replace(leaguePattern,x=>competitions.get(x)||x)
   result=result.split(' · ').map(x=>ru.get(x)||x).join(' · ')
   return norm(result)
 }
 let lang=/^ru\b/i.test(navigator.language)?'ru':'en',lastTitle='Overview'
 try{const saved=localStorage.getItem('tl2.lang');if(saved==='ru'||saved==='en')lang=saved}catch{}
 const state=new WeakMap(),attrs=['placeholder','aria-label','title','aria-valuetext']
 function translate(node,attr){
   const el=attr?node:node.parentElement
   if(!el)return
   const current=attr?node.getAttribute(attr):node.data
   if(!current?.trim())return
   let record=state.get(node)
   const key=attr||'text'
   const raw=record?.[key]?.output===current?record[key].source:current
   const input=raw.trim()
   const translated=lang==='ru'?russian(input,el.closest('.prose')):english(input)
   const output=translated===input?raw:raw.replace(input,()=>translated)
   if(record||raw!==output){
     if(!record){record={};state.set(node,record)}
     record[key]={source:raw,output}
   }
   if(output!==current){
     if(attr)node.setAttribute(attr,output)
     else node.data=output
   }
 }
 function walk(node){
   if(node.nodeType===3){
     if(!node.parentElement?.closest('script,style,noscript,.brand,[data-language],[data-verbatim],.portrait,.face,.bio h2'))translate(node)
     return
   }
   if(node.nodeType!==1||node.matches('script,style,noscript,[data-language],[data-verbatim]'))return
   if(node.classList.contains('winter'))node.lang=lang
   for(const key of attrs)if(node.hasAttribute(key))translate(node,key)
   for(const item of node.childNodes)walk(item)
 }
 const observer=new MutationObserver(changes=>{
   for(const change of changes){
     if(!change.target.isConnected)continue
     if(change.type==='attributes')translate(change.target,change.attributeName)
     else if(change.type==='characterData')walk(change.target)
     else for(const child of change.addedNodes)if(child.isConnected)walk(child)
   }
 })
 function title(value){
   lastTitle=value
   document.title=(lang==='ru'?ru.get(value)||value:value)+' · TransferLab'
 }
 function setLanguage(next,persist){
   lang=next
   if(persist)try{localStorage.setItem('tl2.lang',lang)}catch{}
   document.documentElement.lang=lang
   document.querySelectorAll('[data-language]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.language===lang)))
   observer.disconnect()
   walk(document.body)
   title(lastTitle)
   observer.observe(document.body,{childList:true,characterData:true,attributes:true,attributeFilter:attrs,subtree:true})
 }
 document.querySelectorAll('[data-language]').forEach(b=>b.onclick=()=>setLanguage(b.dataset.language,true))
 setLanguage(lang,false)
 return {title}
})()
