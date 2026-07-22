const startButton = document.querySelector('#start');
const notice = document.querySelector('#notice');
const phase = document.querySelector('.phase');
const resultPanel = document.querySelector('#results');

const labels = {
  waiting: '等待中', queued: '排队中', running: '运行中',
  completed: '已完成', failed: '失败', blocked: '已阻塞',
};

function escapeHtml(value) {
  return value.replace(/[&<>"']/g, (char) => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#039;',
  })[char]);
}

function inlineMarkdown(value) {
  return escapeHtml(value)
    .replace(/`([^`]+)`/g, '<code>$1</code>')
    .replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>')
    .replace(/\*([^*]+)\*/g, '<em>$1</em>');
}

function renderMarkdown(markdown) {
  const lines = markdown.replace(/\r\n/g, '\n').split('\n');
  const html = [];
  let inCode = false;
  let code = [];
  let listType = null;

  const closeList = () => {
    if (listType) html.push(`</${listType}>`);
    listType = null;
  };

  for (let index = 0; index < lines.length; index += 1) {
    const line = lines[index];
    if (line.startsWith('```')) {
      closeList();
      if (inCode) {
        html.push(`<pre><code>${escapeHtml(code.join('\n'))}</code></pre>`);
        code = [];
      }
      inCode = !inCode;
      continue;
    }
    if (inCode) {
      code.push(line);
      continue;
    }

    const cells = line.trim().split('|').slice(1, -1).map((cell) => cell.trim());
    const next = lines[index + 1] || '';
    if (cells.length && /^\s*\|?(\s*:?-+:?\s*\|)+\s*$/.test(next)) {
      closeList();
      html.push(`<div class="table-wrap"><table><thead><tr>${cells.map((cell) => `<th>${inlineMarkdown(cell)}</th>`).join('')}</tr></thead><tbody>`);
      index += 1;
      while (index + 1 < lines.length && lines[index + 1].includes('|')) {
        const row = lines[index + 1].trim().split('|').slice(1, -1);
        if (!row.length) break;
        html.push(`<tr>${row.map((cell) => `<td>${inlineMarkdown(cell.trim())}</td>`).join('')}</tr>`);
        index += 1;
      }
      html.push('</tbody></table></div>');
      continue;
    }

    const heading = line.match(/^(#{1,6})\s+(.+)$/);
    if (heading) {
      closeList();
      const level = heading[1].length;
      html.push(`<h${level}>${inlineMarkdown(heading[2])}</h${level}>`);
      continue;
    }
    const list = line.match(/^\s*([-*+] |\d+\. )(.+)$/);
    if (list) {
      const wanted = /\d/.test(list[1]) ? 'ol' : 'ul';
      if (listType !== wanted) {
        closeList();
        html.push(`<${wanted}>`);
        listType = wanted;
      }
      html.push(`<li>${inlineMarkdown(list[2])}</li>`);
      continue;
    }

    closeList();
    if (/^\s*---+\s*$/.test(line)) html.push('<hr>');
    else if (line.startsWith('> ')) html.push(`<blockquote>${inlineMarkdown(line.slice(2))}</blockquote>`);
    else if (line.trim()) html.push(`<p>${inlineMarkdown(line)}</p>`);
  }
  closeList();
  if (inCode) html.push(`<pre><code>${escapeHtml(code.join('\n'))}</code></pre>`);
  return html.join('');
}

function updateWorkflow(workflow) {
  phase.textContent = labels[workflow.status] || workflow.status;
  for (const [name, agent] of Object.entries(workflow.agents)) {
    const card = document.querySelector(`[data-agent="${name}"]`);
    card.dataset.status = agent.status;
    card.querySelector('time').textContent = labels[agent.status] || agent.status;
    const eventList = card.querySelector('.agent-events');
    if (eventList) {
      eventList.replaceChildren();
      for (const event of (agent.events || []).slice(-8)) {
        const item = document.createElement('li');
        const isDelegation = event.tool === 'delegate_task';
        if (event.event === 'tool.started') {
          item.textContent = isDelegation ? '正在委派专业子 Agent…' : `正在使用工具：${event.tool || '未知工具'}`;
        } else if (event.event === 'tool.completed') {
          item.textContent = isDelegation ? '子 Agent 委派已返回' : `工具已完成：${event.tool || '未知工具'}`;
        } else if (event.event === 'run.completed') item.textContent = '编排与汇总已完成';
        else if (event.event === 'run.failed') item.textContent = 'Hermes Run 执行失败';
        else if (event.event === 'run.cancelled') item.textContent = 'Hermes Run 已取消';
        if (item.textContent) eventList.append(item);
      }
    }
  }

  if (workflow.status === 'failed') {
    notice.textContent = workflow.error || '任务执行失败。';
  }

  const outputs = Object.entries(workflow.agents).filter(([, agent]) => agent.output);
  if (outputs.length) {
    resultPanel.classList.remove('empty-result');
    resultPanel.replaceChildren();
    const titles = { orchestrator: '多 Agent 协作结果' };
    for (const [name, agent] of outputs) {
      const section = document.createElement('section');
      const heading = document.createElement('h2');
      const content = document.createElement('div');
      heading.textContent = titles[name];
      content.className = 'markdown-body';
      content.innerHTML = renderMarkdown(agent.output);
      section.className = 'result-section';
      section.append(heading, content);
      resultPanel.append(section);
    }
  }
}

async function poll(workflowId) {
  while (true) {
    const response = await fetch(`/api/workflows/${workflowId}`);
    if (!response.ok) throw new Error('无法读取任务状态');
    const workflow = await response.json();
    updateWorkflow(workflow);
    if (['completed', 'failed'].includes(workflow.status)) return workflow;
    await new Promise((resolve) => setTimeout(resolve, 1200));
  }
}

startButton.addEventListener('click', async () => {
  const company = document.querySelector('#company').value.trim();
  const position = document.querySelector('#position').value.trim();
  const jd = document.querySelector('#jd').value.trim();
  const relatedWork = document.querySelector('#related-work').value.trim();
  const resume = document.querySelector('#resume').files[0];

  if (!company || !position || !jd || !resume) {
    notice.textContent = '请填写公司、岗位和 JD，并选择一份 .tex 简历。';
    return;
  }

  const form = new FormData();
  form.append('company', company);
  form.append('position', position);
  form.append('jd', jd);
  form.append('related_work', relatedWork);
  form.append('resume', resume);

  startButton.disabled = true;
  notice.textContent = '正在创建任务……';
  try {
    const response = await fetch('/api/workflows', { method: 'POST', body: form });
    const body = await response.json();
    if (!response.ok) throw new Error(body.detail || '创建任务失败');
    updateWorkflow(body);
    notice.textContent = '任务已提交，编排 Agent 正在组织子 Agent 协作。';
    const completed = await poll(body.id);
    if (completed.status === 'completed') notice.textContent = '多 Agent 协作已完成。';
  } catch (error) {
    notice.textContent = error.message;
  } finally {
    startButton.disabled = false;
  }
});
