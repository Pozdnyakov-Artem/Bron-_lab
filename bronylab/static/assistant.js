'use strict';

const assistantForm = $('assistant-form');
let assistantRequest;

function assistantElement(tag, text, className) {
  const element = document.createElement(tag);
  if (text) element.textContent = text;
  if (className) element.className = className;
  return element;
}

function assistantSlot(item, date, start, end, duration) {
  const button = assistantElement('button', `${start}–${end}`, 'slot');
  button.type = 'button';
  button.addEventListener('click', async () => {
    const free = await openDetail(item, date);
    if (!free || state.selected?.id !== item.id || $('detail-date').value !== date) return;
    const neededEnd = timeOf(Math.min(mins(end), mins(start) + (duration || 60)));
    if (!free.some(([from, to]) => from <= start && to >= neededEnd)) {
      showError('booking-error', 'Этот интервал изменился. Выберите время в обновлённом расписании.');
      return;
    }
    $('start-time').value = start;
    $('end-time').value = neededEnd;
  });
  return button;
}

function renderAssistant(data) {
  if (data.kind !== 'equipment') {
    showError('assistant-status', data.message);
    return;
  }
  if (!data.results.length) {
    showError('assistant-status', 'Подходящего оборудования в каталоге не нашлось. Уточните задачу или тип предмета.');
    return;
  }
  const period = data.date_from === data.date_to ? numberDate(data.date_from)
    : `${numberDate(data.date_from)} — ${numberDate(data.date_to)}`;
  showError('assistant-status', `${period} · время Новосибирска` +
    (data.duration_minutes ? ` · от ${data.duration_minutes} мин` : ''));
  $('assistant-results').replaceChildren(...data.results.map(({equipment, days}, index) => {
    const card = assistantElement('details', '', 'assistant-item');
    card.open = index === 0;
    const title = assistantElement('summary', equipment.name);
    if (equipment.demo) title.append(assistantElement('span', 'Демо', 'demo-label'));
    const location = assistantElement('p', equipment.location);
    card.append(title, location);
    if (!days.length) card.append(assistantElement('p', 'В этом периоде подходящих свободных интервалов нет.'));
    for (const {date, slots} of days) {
      const row = assistantElement('div', '', 'assistant-day');
      row.append(assistantElement('strong', numberDate(date)),
        ...slots.map(([start, end]) => assistantSlot(equipment, date, start, end, data.duration_minutes)));
      card.append(row);
    }
    return card;
  }));
}

assistantForm.addEventListener('reset', () => {
  assistantRequest?.abort();
  $('assistant-submit').disabled = false;
});

assistantForm.addEventListener('submit', async event => {
  event.preventDefault();
  const query = $('assistant-query').value.trim();
  if (!query) {
    showError('assistant-status', 'Введите вопрос об оборудовании или бронировании.');
    return;
  }
  const controller = new AbortController();
  assistantRequest = controller;
  const date = $('assistant-date').value || null;
  $('assistant-results').replaceChildren();
  $('assistant-submit').disabled = true;
  showError('assistant-status', 'Подбираем оборудование и проверяем расписание…');
  try {
    const data = await api('/api/assistant', {
      method:'POST', body:JSON.stringify({query, date}), signal:controller.signal,
    });
    if (!controller.signal.aborted) renderAssistant(data);
  } catch (error) {
    if (!controller.signal.aborted) showError('assistant-status', error.message);
  } finally {
    if (assistantRequest === controller) $('assistant-submit').disabled = false;
  }
});
