# Примеры взаимодействия с моделями

## Модель A: `openai/gpt-4o-mini`

Статья: [The Last Ditch : Cancel Culture Comes for the Bar It Built](https://pjmedia.com/eric-florack/2026/09/28/the-last-ditch-cancel-culture-comes-for-the-bar-it-built-n4957713)

### Запрос

```text
Заголовок: The Last Ditch : Cancel Culture Comes for the Bar It Built
Источник: pjmedia.com
Страна источника: United States
Язык: English
Дата обнаружения в GDELT: 2026-09-28 16:45:00+00:00
Исследуемый случай: cancel_culture

Текст статьи (фрагмент):
Greetings and all that. Welcome to Monday, Sept. 28, 2026. Somewhere out there, a neighbor is about to be neighborly whether you asked for it or not.
My calendar says it's Drink Beer Day, Family Day, Good Neighbor Day, Strawberry Cream Pie Day, and World Rabies Day. Sit down to dinner with the family, wave at the guy next door, pour yourself a cold one after work, and finish with strawberry cream pie, but skip the rabies celebration entirely and just keep your dog's shots current.
Today in History: 1066: William, Duke of Normandy, lands at Pevensey Bay in southeastern England, beginning the Norman Conquest. 1542: Explorer Juan Rodríguez Cabrillo lands near present-day San Diego, becoming the first European to reach what will become California. 1781: Revolutionary War forces, backed by a French fleet, begin the siege of Yorktown, Virginia. 1787: Congress votes to send the just-completed Constitution to the state legislatures for ratification. 1850: Congress abolishes flogging as a punishment in the Navy. 1912: W.C. Handy's "The Memphis Blues" goes on sale in Memphis, and the first 1,000 copies sell out in three days. 1924: Two Army planes, Chicago and New Orleans , land in Seattle, completing the first round-the-world flight after 175 days. 1928: Alexander Fleming discovers penicillin, the first antibiotic. 1939: Germany and the Soviet Union agree on a plan to partition Poland. 1958: French voters approve a new constitution, establishing the Fifth Republic. 1980: PBS premieres Cosmos: A Personal Voyage , hosted by astronomer Carl Sagan. 1994: The ferry Estonia sinks in the Baltic Sea, killing 852 people. 2015: NASA announces evidence of liquid water flowing on Mars.
Birthdays Today include: Brigitte Bardot , the late act
```

### Ответ

```json
{
  "subject": "Last Ditch Bar and Arts Venue",
  "category": "company",
  "event_type": "backlash",
  "reason": "relaxation of mask policy perceived as pandering to capitalism and white supremacy",
  "tone": "negative",
  "is_cancellation": "yes",
  "confidence": 0.8,
  "evidence": "A passionate faction in the Last Ditch community didn’t think it was at all reasonable. Those patrons thought it was a 'pander' to 'capitalism and white supremacy.'"
}
```

### Разобранный результат

- subject: Last Ditch Bar and Arts Venue
- category: company
- tone: negative
- is_cancellation: yes
- confidence: 0.8

## Модель B: `mistralai/mistral-small-3.2-24b-instruct`

Статья: [The Last Ditch : Cancel Culture Comes for the Bar It Built](https://pjmedia.com/eric-florack/2026/09/28/the-last-ditch-cancel-culture-comes-for-the-bar-it-built-n4957713)

### Запрос

```text
Заголовок: The Last Ditch : Cancel Culture Comes for the Bar It Built
Источник: pjmedia.com
Страна источника: United States
Язык: English
Дата обнаружения в GDELT: 2026-09-28 16:45:00+00:00
Исследуемый случай: cancel_culture

Текст статьи (фрагмент):
Greetings and all that. Welcome to Monday, Sept. 28, 2026. Somewhere out there, a neighbor is about to be neighborly whether you asked for it or not.
My calendar says it's Drink Beer Day, Family Day, Good Neighbor Day, Strawberry Cream Pie Day, and World Rabies Day. Sit down to dinner with the family, wave at the guy next door, pour yourself a cold one after work, and finish with strawberry cream pie, but skip the rabies celebration entirely and just keep your dog's shots current.
Today in History: 1066: William, Duke of Normandy, lands at Pevensey Bay in southeastern England, beginning the Norman Conquest. 1542: Explorer Juan Rodríguez Cabrillo lands near present-day San Diego, becoming the first European to reach what will become California. 1781: Revolutionary War forces, backed by a French fleet, begin the siege of Yorktown, Virginia. 1787: Congress votes to send the just-completed Constitution to the state legislatures for ratification. 1850: Congress abolishes flogging as a punishment in the Navy. 1912: W.C. Handy's "The Memphis Blues" goes on sale in Memphis, and the first 1,000 copies sell out in three days. 1924: Two Army planes, Chicago and New Orleans , land in Seattle, completing the first round-the-world flight after 175 days. 1928: Alexander Fleming discovers penicillin, the first antibiotic. 1939: Germany and the Soviet Union agree on a plan to partition Poland. 1958: French voters approve a new constitution, establishing the Fifth Republic. 1980: PBS premieres Cosmos: A Personal Voyage , hosted by astronomer Carl Sagan. 1994: The ferry Estonia sinks in the Baltic Sea, killing 852 people. 2015: NASA announces evidence of liquid water flowing on Mars.
Birthdays Today include: Brigitte Bardot , the late act
```

### Ответ

```json
{
  "subject": "Last Ditch Bar and Arts Venue",
  "category": "company",
  "event_type": "boycott",
  "reason": "relaxation of mask policy",
  "tone": "negative",
  "is_cancellation": "yes",
  "confidence": 0.8,
  "evidence": "social media pile-ons and a heated community meeting"
}
```

### Разобранный результат

- subject: Last Ditch Bar and Arts Venue
- category: company
- tone: negative
- is_cancellation: yes
- confidence: 0.8
