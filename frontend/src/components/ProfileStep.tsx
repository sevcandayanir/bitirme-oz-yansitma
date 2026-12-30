import { useEffect, useRef, type ReactNode } from 'react'
import { type Profile, type Question, type STEPS } from '../api/profile'

type Props = {
  step: (typeof STEPS)[number]
  progress?: { current: number; total: number }
  profile: Profile
  onChange: (key: keyof Profile, value: string | null) => void
  onSubmit: () => void
  children: ReactNode // düğmeler
}

export function ProfileStep({ step, progress, profile, onChange, onSubmit, children }: Props) {
  const heading = useRef<HTMLHeadingElement>(null)
  // Adım değişince ekran okuyucu ve klavye yeni bölümden başlar.
  useEffect(() => heading.current?.focus({ preventScroll: true }), [])

  const field = (question: Question) => {
    const value = profile[question.key]
    if (question.kind === 'text') {
      const props = {
        value: value ?? '',
        maxLength: question.max,
        onChange: (e: { target: { value: string } }) =>
          onChange(question.key, e.target.value || null),
      }
      return (
        <label key={question.key}>
          {question.text}
          <span className="hint">{question.hint}</span>
          {question.long ? <textarea rows={2} {...props} /> : <input {...props} />}
        </label>
      )
    }
    return (
      <fieldset key={question.key} className="choices">
        <legend>{question.text}</legend>
        {question.options.map(([option, label]) => (
          <label key={option} className="choice">
            <input
              type="radio"
              name={question.key}
              checked={value === option}
              onChange={() => onChange(question.key, option)}
            />
            {label}
          </label>
        ))}
        {value && (
          <button
            type="button"
            className="clear-choice"
            onClick={() => onChange(question.key, null)}
          >
            Boş bırak
          </button>
        )}
      </fieldset>
    )
  }

  return (
    <form
      onSubmit={(event) => {
        event.preventDefault()
        onSubmit()
      }}
    >
      {progress && (
        <div className="step-progress">
          <p className="hint">
            Bölüm {progress.current} / {progress.total}
          </p>
          <progress value={progress.current} max={progress.total} aria-hidden="true" />
        </div>
      )}
      <h2 ref={heading} tabIndex={-1} className="subhead">
        {step.title}
      </h2>
      {step.questions.map(field)}
      {children}
    </form>
  )
}
