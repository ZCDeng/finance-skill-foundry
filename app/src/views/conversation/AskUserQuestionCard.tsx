import { useState } from 'react';
import { RadioCard } from '../../components/boardui/base/radio/radio-card.js';
import { RadioGroup } from '../../components/boardui/base/radio/radio.js';
import { CheckboxCard } from '../../components/boardui/base/checkbox/checkbox-card.js';
import { Textarea } from '../../components/ui/textarea.js';
import { Button } from '../../components/ui/button.js';
import { object, records, string, type Data } from './conversation.js';

function question(args: Data) {
  const options = (Array.isArray(args.options) ? args.options : []).map(option => object(option)
    ? {label: string(option.label), description: string(option.description)}
    : {label: string(option), description: ''}).filter(option => option.label);
  return {label: string(args.question) || string(args.header) || '补充说明', options,
    multiple: args.multiSelect === true || args.multi_select === true || args.multiple === true};
}

export function AskUserQuestionCard({calls, busy, onSubmit}: {
  calls: Data[]; busy: boolean; onSubmit: (answers: unknown[]) => void;
}) {
  const [selected, setSelected] = useState<Record<string, string[]>>({});
  const groups = calls.map(call => {
    const questions = records(call.questions);
    return (questions.length ? questions : [call]).map(question);
  });
  const choose = (key: string, values: string[]) => setSelected(current => ({...current, [key]: values}));
  const total = groups.reduce((count, rows) => count + rows.length, 0);
  const answered = groups.reduce((count, rows, i) =>
    count + rows.filter((_, j) => selected[i + ':' + j]?.[0]?.trim()).length, 0);
  const complete = total > 0 && answered === total;
  function submit() {
    // The server expects one result per external call, even for a nested questionnaire.
    onSubmit(groups.map((group, i) => {
      const results = group.map(({multiple}, j) => {
        const values = selected[i + ':' + j];
        return multiple ? values : values[0].trim();
      });
      return Array.isArray(calls[i].questions) ? results : results[0];
    }));
  }
  return <section aria-label="待回答的问题" className="fa-chat-card fa-chat-questions">
    <div className="fa-questions-title"><strong>需要你确认</strong><small>已回答 {answered} / {total}</small></div>
    {groups.map((group, i) => group.map(({label, options, multiple}, j) => {
      const key = i + ':' + j;
      const values = selected[key] ?? [];
      return <fieldset key={key} disabled={busy}>
        <legend>{label}{multiple && <small> · 可多选</small>}</legend>
        {!options.length ? <Textarea aria-label={label} value={values[0] ?? ''} rows={2}
          onChange={event => choose(key, [event.target.value])}/> :
          multiple ? options.map(({label, description}) => <CheckboxCard key={label} title={label} description={description || undefined}
            isDisabled={busy} isSelected={values.includes(label)} onChange={checked =>
              choose(key, checked ? [...values, label] : values.filter(value => value !== label))}/>) :
          <RadioGroup aria-label={label} isDisabled={busy} value={values[0] ?? ''} onChange={value => choose(key, [value])}>
            {options.map(({label, description}) => <RadioCard key={label} value={label} title={label} description={description || undefined}/>)}
          </RadioGroup>}
      </fieldset>;
    }))}
    <Button type="button" size="sm" disabled={busy || !complete} onClick={submit}>提交回答</Button>
  </section>;
}
