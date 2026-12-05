// mockup: one person's reminders, as plan A keeps them: each the reminder in words and its settings. The reminders'
// own store replaces it.
import { blankRepeat, dayText, ymdOf } from './reminders-model';
import type { Reminder, Repeat } from './reminders-model';

export function mockReminders(now: number = Date.now()): Reminder[] {
  const at = (days: number, hour: number, minute = 0) => {
    const d = new Date(now);
    d.setDate(d.getDate() + days);
    d.setHours(hour, minute, 0, 0);
    return d.getTime();
  };
  /** A time already past, for the history: the day before when today's has not come yet. */
  const past = (days: number, hour: number, minute = 0) => (at(days, hour, minute) <= now ? at(days, hour, minute) : at(days - 1, hour, minute));
  const ymd = (days: number) => ymdOf(new Date(at(days, 12)));
  /** The next time this month and day come round. */
  const nextDate = (month: number, day: number) => {
    const d = new Date(new Date(now).getFullYear(), month - 1, day, 12);
    if (d.getTime() <= now) d.setFullYear(d.getFullYear() + 1);
    return d;
  };
  /** Days from today to the next given weekday (0 is Sunday), today included. */
  const toWeekday = (wd: number) => (wd - new Date(now).getDay() + 7) % 7;
  const say = (d: string) => dayText(d, now);
  const repeat = (more: Partial<Repeat>): Repeat => ({ ...blankRepeat(), ...more });

  const firstOfMonth = (() => {
    const d = new Date(now);
    return new Date(d.getFullYear(), d.getMonth() + 1, 1, 12);
  })();
  const insurance = ymdOf(nextDate(3, 15));
  const birthday = nextDate(3, 3);
  const giftBy = ymdOf(new Date(birthday.getFullYear(), birthday.getMonth(), birthday.getDate() - 1, 12));
  const trip = ymdOf(nextDate(6, 1));
  const invite = ymd(2);

  const base = {
    person: '',
    place: '',
    date: '',
    time: '',
    dayPart: '' as const,
    deadline: '',
    early: [],
    repeat: null,
    weight: 'medium' as const,
    standing: 'open' as const,
    record: [],
    keptBy: 'you' as const,
    followsUp: true,
    nextLook: null,
    wordsBehind: false
  };

  return [
    {
      ...base,
      id: 'trash',
      title: 'Take out the trash',
      words:
        'Take the trash out this evening, before the morning pickup. Bring it up after dinner, and once more late in the evening if he has not said it is out. Each week it ends when he says it is done. Once the pickup has passed it has no point until next week. He asked for it.',
      date: ymd(toWeekday(4)),
      time: '18:30',
      repeat: repeat({ weekdays: [4] }),
      record: [{ at: past(-7, 18, 30), text: 'Reminded you. You replied: "Done, it\'s out."' }],
      nextLook: at(toWeekday(4), 21, 30)
    },
    {
      ...base,
      id: 'pill',
      title: 'Take the pill',
      words:
        'Take the pill at 8 every morning. Said at 8, plainly, because the time matters. It goes on until he says to stop. Missing it does real harm. He asked for it.',
      date: ymd(1),
      time: '08:00',
      repeat: repeat({ unit: 'days' }),
      weight: 'strong',
      followsUp: false,
      record: [{ at: past(0, 8), text: 'Reminded you at the set time' }]
    },
    {
      ...base,
      id: 'water',
      title: 'Drink water',
      words:
        'Drink water through the day, every couple of hours while he is up, never in the middle of something. A missed one simply passes. A small thing. He asked for it.',
      date: ymd(0),
      dayPart: 'afternoon',
      repeat: repeat({ every: 2, unit: 'hours' }),
      weight: 'weak',
      record: [{ at: past(0, 16), text: 'Held back: you were in meetings until 5' }],
      nextLook: at(1, 10, 30)
    },
    {
      ...base,
      id: 'book',
      title: 'Ask Karim for the book back',
      words:
        'Ask Karim to give Dune back. It comes back when he sees Karim or talks to him. Karim is coming over tomorrow evening, so bring it up before he arrives. Done when he has the book, or has asked. If months pass with no Karim, it fades. He asked for it.',
      person: 'Karim',
      weight: 'weak',
      record: [{ at: past(0, 21, 10), text: 'Brought back by your message: "Karim is coming over tomorrow evening."' }],
      nextLook: at(1, 18)
    },
    {
      ...base,
      id: 'invite',
      title: "Answer Sam's wedding invitation",
      words: `Answer Sam's wedding invitation by ${say(invite)}. A yes or a no is enough. Done when he says he answered. After ${say(invite)} it is late and awkward, so it grows more pressing as the day comes. He asked for it.`,
      person: 'Sam',
      deadline: invite,
      record: [{ at: past(0, 18, 30), text: 'Reminded you, with the trash. You replied: "Tomorrow, promise."' }],
      nextLook: at(1, 18, 30)
    },
    {
      ...base,
      id: 'doctor',
      title: 'The doctor',
      words: `He sees the doctor on ${say(ymd(5))} at 3 PM. The clinic is across town, so he leaves early. Once the visit is over, ask how it went. It matters. He asked for it.`,
      place: 'The clinic',
      date: ymd(5),
      time: '15:00',
      early: ['1d', '1h'],
      weight: 'strong',
      nextLook: at(6, 19)
    },
    {
      ...base,
      id: 'filter',
      title: 'Change the AC filter',
      words:
        'Change the filter of the living room AC, three months after the last change. Done when he says it is changed, and it counts again from that day. A small thing. He asked for it.',
      date: ymd(9),
      dayPart: 'morning',
      repeat: repeat({ every: 3, unit: 'months', monthDay: new Date(at(9, 12)).getDate(), from: 'done' }),
      weight: 'weak',
      nextLook: at(9, 10)
    },
    {
      ...base,
      id: 'rent',
      title: 'The rent',
      words: 'The rent, on the 1st of every month.',
      date: ymdOf(firstOfMonth),
      repeat: repeat({ unit: 'months', monthDay: 1 }),
      early: ['2d'],
      followsUp: false
    },
    {
      ...base,
      id: 'gym',
      title: 'Go to the gym',
      words:
        'Go to the gym three times a week, for the seven weeks of the program. Any days will do; nudge him by Thursday if the week has none yet. He asked for it.',
      date: ymd(1),
      dayPart: 'evening',
      repeat: repeat({ rhythm: 'timesAWeek', timesAWeek: 3, ends: 'count', endCount: 21 }),
      record: [{ at: past(-2, 19), text: 'Reminded you. You replied: "Went today."' }],
      nextLook: at(1, 17)
    },
    {
      ...base,
      id: 'insurance',
      title: 'Renew the car insurance',
      words: `The car insurance runs out on ${say(insurance)}. He mentioned it, and Hiro said it would keep it. Worth raising weeks before, since a renewal needs papers. Done when he says it is renewed. Once it has lapsed, driving is a real risk. Raise it once or twice, and let it go if he never picks it up.`,
      deadline: insurance,
      repeat: repeat({ unit: 'years' }),
      keptBy: 'hiro',
      weight: 'strong',
      nextLook: at(20, 10)
    },
    {
      ...base,
      id: 'birthday',
      title: "His wife's birthday",
      words: `His wife's birthday is on ${say(ymdOf(birthday))}. A week before, for the gift, and on the morning itself. The day after, it has lost its value. It matters a lot. He asked for it.`,
      date: ymdOf(birthday),
      dayPart: 'morning',
      early: ['1w'],
      repeat: repeat({ unit: 'years' }),
      weight: 'strong',
      nextLook: at(80, 10)
    },
    {
      ...base,
      id: 'gift',
      title: 'Buy her a gift',
      words: `Buy a gift before his wife's birthday on ${say(ymdOf(birthday))}. Raise it with the birthday, a week before. Done when he says he has it. After the birthday it has no point. It matters. He asked for it.`,
      deadline: giftBy,
      nextLook: at(80, 10)
    },
    {
      ...base,
      id: 'passport',
      title: 'Renew the passport before the June trip',
      words:
        'Renew the passport before the trip to Lisbon in June. A renewal takes a few weeks, so bring it up in January, and keep at it as June comes closer. Done when the new passport is in his hands. Left too late, the trip itself is at risk. He asked for it.',
      deadline: trip,
      weight: 'strong',
      nextLook: at(32, 10)
    },
    {
      ...base,
      id: 'milk',
      title: 'Buy milk',
      words:
        'Buy milk at the supermarket. It comes back when he says he is going there, or is on his way. Done when he has bought it. If days pass, it fades. A small thing. He asked for it.',
      place: 'The supermarket',
      weight: 'weak'
    },
    {
      ...base,
      id: 'solar',
      title: 'Look into solar panels',
      words:
        'Look into solar panels for the house, someday. Nothing brings it back but the subject: the electricity bill, the roof, the summer. Done when he has looked into it, or lets it go. It fades with time. He asked for it.',
      weight: 'weak'
    },
    {
      ...base,
      id: 'piano',
      title: 'Piano lesson for Lina',
      words: 'Lina has piano every Saturday at 10 AM. Paused while the teacher is away.',
      date: ymd(toWeekday(6) || 7),
      time: '10:00',
      repeat: repeat({ weekdays: [6] }),
      standing: 'paused',
      record: [{ at: past(-3, 20), text: 'Paused by you: "The teacher is away until January."' }]
    },
    {
      ...base,
      id: 'bill',
      title: 'Pay the electricity bill',
      words: 'Pay the electricity bill before it is due. Done when he says it is paid. Past its date it grows more pressing, because of the late fee. He asked for it.',
      standing: 'done',
      record: [
        { at: past(-2, 10), text: 'Reminded you. You replied: "I\'ll do it this week."' },
        { at: past(0, 11, 5), text: 'Marked done: you said it was paid' }
      ]
    },
    {
      ...base,
      id: 'bank',
      title: 'Call the bank when they open',
      words: 'Call the bank about the blocked card when they open at 9:30. Done when he says the card is sorted. He asked for it.',
      date: ymd(0),
      time: '09:30',
      standing: 'done',
      record: [
        { at: past(0, 9, 30), text: 'Reminded you at the set time' },
        { at: past(0, 11, 5), text: 'Marked done: you said the card is sorted' }
      ]
    },
    {
      ...base,
      id: 'sale',
      title: 'The winter sale at the bookshop',
      words: 'Go by the bookshop while its winter sale is on. When the sale ends, it has no point any more. A small thing. He asked for it.',
      place: 'The bookshop',
      deadline: ymd(-1),
      weight: 'weak',
      standing: 'dropped',
      record: [{ at: past(-1, 20), text: 'Dropped: the sale ended' }]
    }
  ];
}
