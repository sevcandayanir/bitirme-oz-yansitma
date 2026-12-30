import { useEffect, useRef, useState } from 'react'
import { EMPTY_TEST, TEST_QUESTIONS, type TestAnswers } from '../api/profile'

type Props = {
  initial: TestAnswers
  busy: boolean
  onFinish: (answers: TestAnswers) => void
  onCancel: () => void
  cancelLabel: string
}

// Yalnızca kişinin seçtikleri gösterilir; puan, tip ya da yorum yoktur.
export function TestSummary({ answers }: { answers: TestAnswers }) {
  return (
    <dl className="test-summary">
      {TEST_QUESTIONS.filter((q) => answers[q.key]).map((q) => (
        <div key={q.key}>
          <dt>{q.text}</dt>
          <dd>{q.options.find(([value]) => value === answers[q.key])?.[1]}</dd>
        </div>
      ))}
    </dl>
  )
}

export function IntroTest({ initial, busy, onFinish, onCancel, cancelLabel }: Props) {
  const [answers, setAnswers] = useState<TestAnswers>({ ...EMPTY_TEST, ...initial })
  const [index, setIndex] = useState(0)
  const heading = useRef<HTMLHeadingElement>(null)
  const question = TEST_QUESTIONS[index]
  const last = index === TEST_QUESTIONS.length - 1

  // Soru değişince ekran okuyucu ve klavye yeni sorudan başlar.
  useEffect(() => heading.current?.focus(), [index])

  function next(updated: TestAnswers) {
    setAnswers(updated)
    if (last) onFinish(updated)
    else setIndex(index + 1)
  }

  return (
    <div className="intro-test">
      <p className="hint">
        Soru {index + 1} / {TEST_QUESTIONS.length}
      </p>
      <progress value={index + 1} max={TEST_QUESTIONS.length} aria-hidden="true" />
      <h2 ref={heading} tabIndex={-1} id="test-question">
        {question.text}
      </h2>
      <form
        onSubmit={(event) => {
          event.preventDefault()
          next(answers)
        }}
      >
        <div className="choices" role="radiogroup" aria-labelledby="test-question">
          {question.options.map(([value, label]) => (
            <label key={value} className="choice">
              <input
                type="radio"
                name={question.key}
                checked={answers[question.key] === value}
                onChange={() => setAnswers({ ...answers, [question.key]: value })}
              />
              {label}
            </label>
          ))}
        </div>
        <div className="actions">
          <button type="submit" className="primary" disabled={busy || !answers[question.key]}>
            {last ? 'Bitir' : 'Devam'}
          </button>
          <button
            type="button"
            className="secondary"
            disabled={busy}
            onClick={() => next({ ...answers, [question.key]: null })}
          >
            Bu soruyu atla
          </button>
          {index > 0 && (
            <button
              type="button"
              className="secondary"
              disabled={busy}
              onClick={() => setIndex(index - 1)}
            >
              Geri
            </button>
          )}
          <button type="button" className="secondary" disabled={busy} onClick={onCancel}>
            {cancelLabel}
          </button>
        </div>
      </form>
    </div>
  )
}
