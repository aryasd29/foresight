/** One small stroke-icon set, so every glyph shares weight and corner style. */
const PATHS = {
  warning: 'M12 4 2.8 19.5h18.4L12 4Zm0 6v4.5m0 2.8v.2',
  check: 'm5 12.5 4.5 4.5L19 7.5',
  wrench: 'M14.5 6.5a4 4 0 0 0-5.2 5.2L4 17l3 3 5.3-5.3a4 4 0 0 0 5.2-5.2l-2.6 2.6-2.4-.6-.6-2.4 2.6-2.6Z',
  search: 'M10.5 17a6.5 6.5 0 1 1 0-13 6.5 6.5 0 0 1 0 13Zm5-1.5L20 20',
  chat: 'M5 5h14v10H10l-5 4V5Z',
  clock: 'M12 21a9 9 0 1 1 0-18 9 9 0 0 1 0 18Zm0-13.5V12l3 2',
  close: 'M6 6l12 12M18 6 6 18',
  bell: 'M6 16.5V11a6 6 0 1 1 12 0v5.5l1.5 1.5h-15L6 16.5ZM10 20.5a2.2 2.2 0 0 0 4 0',
  key: 'M14.5 13.5a4.5 4.5 0 1 0-4-4L3.5 16.5V20h3.5v-2h2v-2h2l1.5-1.5a4.5 4.5 0 0 0 2-1Zm1.5-6.5h.01',
  link: 'M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1.2 1.2M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1.2-1.2',
  send: 'M4 12 20 4l-4 16-4-6.5L4 12Zm8 1.5L20 4',
  play: 'M8 5.5v13l10-6.5-10-6.5Z',
  sun: 'M12 16a4 4 0 1 0 0-8 4 4 0 0 0 0 8Zm0-14v2.5m0 15V22M2 12h2.5m15 0H22M5 5l1.8 1.8m10.4 10.4L19 19M5 19l1.8-1.8M17.2 6.8 19 5',
  moon: 'M20 14.5A8 8 0 0 1 9.5 4a8 8 0 1 0 10.5 10.5Z',
  plus: 'M12 5v14M5 12h14',
  forward: 'm4 6.5 6.5 5.5L4 17.5m8-11 6.5 5.5-6.5 5.5',
  box: 'M4 8l8-4 8 4v8l-8 4-8-4V8Zm0 0 8 4 8-4m-8 4v8',
  bolt: 'M13 3 5 13.5h6L10 21l8-10.5h-6L13 3Z',
  keyboard: 'M3 7h18v10H3V7Zm4 3.5h.1m3 0h.1m3 0h.1m3 0h.1M8 14h8',
  compare: 'M8 4v16M16 4v16M4 8h4m8 8h4M4 16h4m8-8h4',
  chevron: 'm9 6 6 6-6 6',
  logout: 'M14 4h5v16h-5M10 8l-4 4 4 4M6 12h10',
  user: 'M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8Zm-7 8a7 7 0 0 1 14 0',
  move: 'M5 12h14m-4-4 4 4-4 4',
  undo: 'M9 14 4 9l5-5M4 9h10.5a5.5 5.5 0 0 1 0 11H11',
  info: 'M12 21a9 9 0 1 1 0-18 9 9 0 0 1 0 18Zm0-10.5V16m0-8.2v.2',
  help: 'M12 21a9 9 0 1 1 0-18 9 9 0 0 1 0 18Zm-2.6-11.6a2.7 2.7 0 1 1 3.9 2.4c-.8.4-1.3 1-1.3 1.9v.4m0 3v.2',
  upload: 'M12 15V4m-4 4 4-4 4 4M5 15v4h14v-4',
  down: 'm6 9 6 6 6-6',
  home: 'M4 10.5 12 4l8 6.5V20h-5.5v-5.5h-5V20H4v-9.5Z',
  car: 'M4 16.5v-4l1.9-4.6A1.5 1.5 0 0 1 7.3 7h9.4a1.5 1.5 0 0 1 1.4.9l1.9 4.6v4a.5.5 0 0 1-.5.5h-15a.5.5 0 0 1-.5-.5Zm0-4h16M7 17v2m10-2v2m-9.5-4.5h1m7 0h1',
  garage: 'M3 20V9.5L12 4l9 5.5V20M7 20v-7.5h10V20M7 16h10',
  shops: 'M3 20V10l4.5-3.5L12 10v10M12 12.5l4.5-3.5 4.5 3.5V20M2 20h20M6 20v-5h3v5M15 20v-4h3v4',
  chart: 'M4 4v16h16M8.5 16v-4.5m4 4.5V8m4 8v-6',
  sliders: 'M4 7h9m4 0h3M4 17h3m4 0h9M15 5v4M9 15v4',
  users: 'M9.5 11a3.5 3.5 0 1 0 0-7 3.5 3.5 0 0 0 0 7ZM3 20a6.5 6.5 0 0 1 13 0m.5-9a3 3 0 0 0 0-6m4.5 15a6.5 6.5 0 0 0-3.5-5.8',
  calendar: 'M4.5 6h15v14h-15V6Zm0 4.5h15M9 4v4m6-4v4',
  selector: 'm8 9.5 4-4 4 4m-8 5 4 4 4-4',
  enter: 'M19 6v5a3 3 0 0 1-3 3H6m4-4-4 4 4 4',
} as const

export type IconName = keyof typeof PATHS

export function Icon({ name, size = 18 }: { name: IconName; size?: number }) {
  return (
    <svg className="icon" width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor"
      strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d={PATHS[name]} />
    </svg>
  )
}
