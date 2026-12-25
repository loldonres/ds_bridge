import { useEffect, useRef, useState, type ChangeEvent, type FormEvent } from 'react';
import { Paperclip, Send, X } from 'lucide-react';
import { useI18n } from '../i18n';

const API_KEY_STORAGE = 'dsb_playground_key';
const STATE_STORAGE = 'dsb_playground_state_v1';
const MAX_FILE_BYTES = 10 * 1024 * 1024;
const MAX_TOTAL_BYTES = 30 * 1024 * 1024;

interface Meta {
  session: string | null;
  source: string | null;
  queueWait: string | null;
  ttftMs: number | null;
  latencyMs: number;
}

interface Message {
  role: 'user' | 'assistant';
  content: string;
  reasoning?: string;
  meta?: Meta;
  error?: boolean;
  attachmentNames?: string[];
}

interface StoredState {
  messages: Message[];
  conversationId: string | null;
  model: string;
  stream: boolean;
  keepConversation: boolean;
  newChatPending: boolean;
}

interface PendingAttachment {
  id: string;
  name: string;
  mime: string;
  size: number;
  data_base64: string;
}

const MODEL_OPTIONS = ['deepseek-chat', 'deepseek-reasoner', 'deepseek-web'];

function loadStoredState(): StoredState {
  try {
    const raw = localStorage.getItem(STATE_STORAGE);
    if (raw) {
      const parsed = JSON.parse(raw) as Partial<StoredState>;
      return {
        messages: Array.isArray(parsed.messages) ? parsed.messages : [],
        conversationId: typeof parsed.conversationId === 'string' ? parsed.conversationId : null,
        model: typeof parsed.model === 'string' ? parsed.model : 'deepseek-chat',
        stream: parsed.stream !== false,
        keepConversation: parsed.keepConversation === true,
        newChatPending: parsed.newChatPending === true,
      };
    }
  } catch {
    // ignore broken storage
  }
  return {
    messages: [],
    conversationId: null,
    model: 'deepseek-chat',
    stream: true,
    keepConversation: false,
    newChatPending: false,
  };
}

async function fileToBase64(file: File): Promise<string> {
  const buffer = await file.arrayBuffer();
  const bytes = new Uint8Array(buffer);
  let binary = '';
  const chunk = 0x8000;
  for (let i = 0; i < bytes.length; i += chunk) {
    binary += String.fromCharCode(...bytes.subarray(i, i + chunk));
  }
  return btoa(binary);
}

function AssistantContent({ content }: { content: string }) {
  const parts: { type: 'text' | 'code'; text: string; lang?: string }[] = [];
  const re = /```([\w+#.-]*)\n([\s\S]*?)(?:```|$)/g;
  let last = 0;
  let match: RegExpExecArray | null;
  while ((match = re.exec(content)) !== null) {
    if (match.index > last) parts.push({ type: 'text', text: content.slice(last, match.index) });
    parts.push({ type: 'code', lang: match[1] || 'code', text: match[2].replace(/\n$/, '') });
    last = re.lastIndex;
  }
  if (last < content.length) parts.push({ type: 'text', text: content.slice(last) });
  return (
    <>
      {parts.map((part, index) =>
        part.type === 'code' ? (
          <div key={index} className="my-2 overflow-hidden rounded-xl border border-outlines bg-inversesurface">
            <div className="border-b border-outlines px-3 py-1.5 text-[11px] text-inverseonsurface/70">{part.lang}</div>
            <pre className="overflow-x-auto p-3 text-[12px] leading-relaxed text-inverseonsurface">
              <code>{part.text}</code>
            </pre>
          </div>
        ) : (
          <div key={index} className="whitespace-pre-wrap break-words">
            {part.text}
          </div>
        ),
      )}
    </>
  );
}

export default function PlaygroundPage() {
  const { t } = useI18n();
  const initialRef = useRef<StoredState | null>(null);
  if (initialRef.current === null) initialRef.current = loadStoredState();
  const initial = initialRef.current;

  const [apiKey, setApiKey] = useState(localStorage.getItem(API_KEY_STORAGE) ?? '');
  const [model, setModel] = useState(initial.model);
  const [stream, setStream] = useState(initial.stream);
  const [keepConversation, setKeepConversation] = useState(initial.keepConversation);
  const [conversationId, setConversationId] = useState<string | null>(initial.conversationId);
  const [newChatPending, setNewChatPending] = useState(initial.newChatPending);
  const [messages, setMessages] = useState<Message[]>(initial.messages);
  const [input, setInput] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [files, setFiles] = useState<PendingAttachment[]>([]);
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const bottomRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    localStorage.setItem(API_KEY_STORAGE, apiKey);
  }, [apiKey]);

  useEffect(() => {
    const state: StoredState = { messages, conversationId, model, stream, keepConversation, newChatPending };
    try {
      localStorage.setItem(STATE_STORAGE, JSON.stringify(state));
    } catch {
      // storage full or unavailable
    }
  }, [messages, conversationId, model, stream, keepConversation, newChatPending]);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages]);

  const updateLastAssistant = (updater: (message: Message) => Message) => {
    setMessages((prev) => {
      const copy = [...prev];
      for (let i = copy.length - 1; i >= 0; i -= 1) {
        if (copy[i].role === 'assistant') {
          copy[i] = updater(copy[i]);
          break;
        }
      }
      return copy;
    });
  };

  const clearMessages = () => {
    if (loading) return;
    setMessages([]);
    setError(null);
  };

  const newChat = () => {
    if (loading) return;
    setMessages([]);
    setConversationId(null);
    setNewChatPending(true);
    setFiles([]);
    setError(null);
  };

  const onFilesSelected = async (event: ChangeEvent<HTMLInputElement>) => {
    const selected = Array.from(event.target.files ?? []);
    event.target.value = '';
    if (selected.length === 0) return;
    setError(null);
    const accepted: PendingAttachment[] = [];
    let total = files.reduce((sum, file) => sum + file.size, 0);
    for (const file of selected) {
      if (file.size > MAX_FILE_BYTES) {
        setError(t('pg_file_too_large', { name: file.name }));
        continue;
      }
      total += file.size;
      if (total > MAX_TOTAL_BYTES) {
        setError(t('pg_total_too_large'));
        break;
      }
      try {
        const dataBase64 = await fileToBase64(file);
        accepted.push({
          id: `${Date.now()}-${Math.random().toString(36).slice(2)}`,
          name: file.name,
          mime: file.type || 'application/octet-stream',
          size: file.size,
          data_base64: dataBase64,
        });
      } catch {
        setError(t('pg_file_read_error', { name: file.name }));
      }
    }
    if (accepted.length > 0) setFiles((prev) => [...prev, ...accepted]);
  };

  const removeFile = (id: string) => {
    setFiles((prev) => prev.filter((file) => file.id !== id));
  };

  const send = async (event: FormEvent) => {
    event.preventDefault();
    const text = input.trim();
    if ((!text && files.length === 0) || loading) return;
    if (!apiKey.trim()) {
      setError(t('pg_key_required'));
      return;
    }
    setError(null);
    setInput('');

    const outgoingFiles = files;
    const history = [
      ...messages.filter((m) => !m.error).map((m) => ({ role: m.role, content: m.content })),
      { role: 'user' as const, content: text || t('pg_attachments_placeholder') },
    ];
    setFiles([]);
    setMessages((prev) => [
      ...prev,
      {
        role: 'user',
        content: text,
        attachmentNames: outgoingFiles.length > 0 ? outgoingFiles.map((f) => f.name) : undefined,
      },
      { role: 'assistant', content: '' },
    ]);
    setLoading(true);
    const started = performance.now();

    try {
      const headers: Record<string, string> = {
        'Content-Type': 'application/json',
        Authorization: `Bearer ${apiKey.trim()}`,
      };
      if (keepConversation && conversationId) {
        headers['X-Conversation-Id'] = conversationId;
      }
      if (newChatPending) {
        headers['X-New-Chat'] = '1';
      }
      const payload: Record<string, unknown> = { model, messages: history, stream };
      if (outgoingFiles.length > 0) {
        payload.attachments = outgoingFiles.map((file) => ({
          name: file.name,
          mime: file.mime,
          data_base64: file.data_base64,
        }));
      }
      const response = await fetch('/v1/chat/completions', {
        method: 'POST',
        headers,
        body: JSON.stringify(payload),
      });

      if (response.ok && newChatPending) setNewChatPending(false);
      const newConversationId = response.headers.get('X-Bridge-Conversation-Id');
      if (newConversationId) setConversationId(newConversationId);
      const headerMeta = {
        session: response.headers.get('X-Bridge-Session'),
        source: response.headers.get('X-Bridge-Source'),
        queueWait: response.headers.get('X-Bridge-Queue-Wait-Ms'),
      };

      if (!response.ok) {
        let message = t('pg_http_error', { status: response.status });
        try {
          const data = await response.json();
          message = data?.error?.message ?? message;
        } catch {
          // ignore
        }
        updateLastAssistant((m) => ({ ...m, content: message, error: true }));
        return;
      }

      if (stream && response.body) {
        const reader = response.body.getReader();
        const decoder = new TextDecoder();
        let buffer = '';
        let content = '';
        let reasoning = '';
        let ttftMs: number | null = null;
        while (true) {
          const chunk = await reader.read();
          if (chunk.done) break;
          buffer += decoder.decode(chunk.value, { stream: true });
          let index: number;
          while ((index = buffer.indexOf('\n')) !== -1) {
            const line = buffer.slice(0, index).trim();
            buffer = buffer.slice(index + 1);
            if (!line.startsWith('data:')) continue;
            const dataLine = line.slice(5).trim();
            if (!dataLine || dataLine === '[DONE]') continue;
            try {
              const data = JSON.parse(dataLine);
              if (data.error) {
                content = data.error.message ?? t('pg_bridge_error');
                updateLastAssistant((m) => ({ ...m, content, error: true }));
                continue;
              }
              const delta = data.choices?.[0]?.delta ?? {};
              if (delta.content) {
                if (ttftMs === null) ttftMs = Math.round(performance.now() - started);
                content += delta.content;
              }
              if (delta.reasoning_content) {
                if (ttftMs === null) ttftMs = Math.round(performance.now() - started);
                reasoning += delta.reasoning_content;
              }
              updateLastAssistant((m) => ({ ...m, content, reasoning }));
            } catch {
              // ignore malformed chunk
            }
          }
        }
        updateLastAssistant((m) => ({
          ...m,
          content,
          reasoning,
          meta: {
            session: headerMeta.session,
            source: m.meta?.source ?? headerMeta.source,
            queueWait: headerMeta.queueWait,
            ttftMs,
            latencyMs: Math.round(performance.now() - started),
          },
        }));
      } else {
        const data = await response.json();
        const message = data.choices?.[0]?.message ?? {};
        updateLastAssistant((m) => ({
          ...m,
          content: message.content ?? '',
          reasoning: message.reasoning_content,
          meta: {
            session: headerMeta.session,
            source: headerMeta.source,
            queueWait: headerMeta.queueWait,
            ttftMs: null,
            latencyMs: Math.round(performance.now() - started),
          },
        }));
      }
    } catch (err) {
      const message = err instanceof Error ? err.message : String(err);
      updateLastAssistant((m) => ({ ...m, content: t('pg_network_error', { error: message }), error: true }));
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="space-y-5">
      <header>
        <h1 className="text-[22px] font-semibold tracking-tight">{t('pg_title')}</h1>
        <p className="mt-1 text-[13px] text-muted">
          {t('pg_subtitle')}
        </p>
      </header>

      <div className="panel space-y-4 p-4">
        <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
          <div>
            <label className="label" htmlFor="pg-key">{t('pg_key')}</label>
            <input
              id="pg-key"
              className="input font-mono text-[12px]"
              type="password"
              value={apiKey}
              onChange={(e) => setApiKey(e.target.value)}
              placeholder="ds_live_..."
            />
          </div>
          <div>
            <label className="label" htmlFor="pg-model">{t('pg_model')}</label>
            <select id="pg-model" className="input" value={model} onChange={(e) => setModel(e.target.value)}>
              {MODEL_OPTIONS.map((option) => (
                <option key={option} value={option}>{option}</option>
              ))}
            </select>
          </div>
          <div className="flex flex-wrap items-end gap-4 pb-2">
            <label className="flex items-center gap-2 text-[13px] text-ink">
              <input type="checkbox" checked={stream} onChange={(e) => setStream(e.target.checked)} />
              {t('pg_stream')}
            </label>
            <label className="flex items-center gap-2 text-[13px] text-ink">
              <input type="checkbox" checked={keepConversation} onChange={(e) => setKeepConversation(e.target.checked)} />
              {t('pg_remember')}
            </label>
          </div>
        </div>
        <div className="flex flex-wrap items-center justify-between gap-3 border-t border-line pt-3">
          <div className="text-[12px] text-muted" title={conversationId ?? ''}>
            {newChatPending
              ? t('pg_new_chat_pending')
              : conversationId
                ? t('pg_active_dialog', { id: conversationId.slice(0, 8) })
                : t('pg_new_dialog')}
          </div>
          <div className="flex flex-wrap gap-2">
            <button type="button" className="btn-secondary" onClick={clearMessages} disabled={loading || messages.length === 0}>
              {t('pg_clear_messages')}
            </button>
            <button type="button" className="btn-secondary" onClick={newChat} disabled={loading}>
              {t('pg_new_chat')}
            </button>
          </div>
        </div>
      </div>

      {error ? <div className="alert-error">{error}</div> : null}

      <div className="panel flex min-h-[340px] flex-col gap-4 p-5">
        {messages.length === 0 ? (
          <div className="flex flex-1 items-center justify-center py-12 text-[13px] text-muted">
            {t('pg_empty')}
          </div>
        ) : (
          messages.map((message, index) => (
            <div key={index} className={message.role === 'user' ? 'flex justify-end' : 'flex justify-start'}>
              <div
                className={`max-w-[85%] rounded-lg px-4 py-3 text-[14px] ${
                  message.role === 'user'
                    ? 'bg-primary text-onprimary'
                    : message.error
                      ? 'border border-red-200 bg-red-50 text-red-700'
                      : 'border border-line bg-slate-50 text-ink'
                }`}
              >
                {message.role === 'assistant' && message.reasoning ? (
                  <details className="mb-2 rounded-md border border-line bg-white px-3 py-2 text-[12px] text-slate-600" open={message.content === ''}>
                    <summary className="cursor-pointer font-medium text-slate-700">{t('pg_reasoning')}</summary>
                    <div className="mt-1.5 whitespace-pre-wrap font-mono text-[12px]">{message.reasoning}</div>
                  </details>
                ) : null}
                {message.role === 'user' && message.attachmentNames && message.attachmentNames.length > 0 ? (
                  <div className="mb-1.5 flex flex-wrap gap-1.5">
                    {message.attachmentNames.map((name, fileIndex) => (
                      <span key={fileIndex} className="inline-flex items-center gap-1 rounded-md bg-white/20 px-2 py-0.5 text-[11px]">
                        <Paperclip size={11} /> {name}
                      </span>
                    ))}
                  </div>
                ) : null}
                {message.role === 'assistant' && !message.error ? (
                  <AssistantContent content={message.content || (loading && index === messages.length - 1 ? '…' : '')} />
                ) : (
                  <div className="whitespace-pre-wrap break-words">
                    {message.content || (loading && message.role === 'assistant' ? '…' : '')}
                  </div>
                )}
                {message.meta ? (
                  <div className="mt-2.5 flex flex-wrap gap-x-3 gap-y-1 border-t border-line pt-2 text-[11px] text-muted">
                    <span>{t('pg_session')}: {message.meta.session ?? '—'}</span>
                    <span>{t('pg_source')}: {message.meta.source ?? '—'}</span>
                    <span>{t('pg_queue')}: {message.meta.queueWait ?? '—'} {t('ms')}</span>
                    <span>{t('pg_ttft')}: {message.meta.ttftMs ?? '—'} {t('ms')}</span>
                    <span>{t('pg_total')}: {message.meta.latencyMs} {t('ms')}</span>
                  </div>
                ) : null}
              </div>
            </div>
          ))
        )}
        <div ref={bottomRef} />
      </div>

      <form onSubmit={send} className="panel space-y-3 p-4">
        {files.length > 0 ? (
          <div className="flex flex-wrap gap-2">
            {files.map((file) => (
              <span key={file.id} className="inline-flex items-center gap-1.5 rounded-md border border-line bg-slate-50 px-2 py-1 text-[12px] text-slate-700">
                <Paperclip size={12} />
                <span className="max-w-[220px] truncate" title={file.name}>{file.name}</span>
                <span className="text-muted">{t('pg_kb', { size: Math.max(1, Math.round(file.size / 1024)) })}</span>
                <button type="button" onClick={() => removeFile(file.id)} className="ml-1 text-muted hover:text-danger" aria-label={t('pg_remove_file', { name: file.name })}>
                  <X size={13} />
                </button>
              </span>
            ))}
          </div>
        ) : null}
        <div className="flex items-end gap-3">
          <div className="flex-1">
            <label className="label" htmlFor="pg-input">{t('pg_msg_label')}</label>
            <textarea
              id="pg-input"
              className="input h-20"
              value={input}
              onChange={(e) => setInput(e.target.value)}
              placeholder={t('pg_placeholder')}
            />
          </div>
          <input ref={fileInputRef} type="file" multiple className="hidden" onChange={(e) => void onFilesSelected(e)} />
          <button type="button" className="btn-secondary" onClick={() => fileInputRef.current?.click()} disabled={loading}>
            <Paperclip size={14} /> {t('pg_files')}
          </button>
          <button type="submit" className="btn-primary" disabled={loading}>
            <Send size={14} /> {loading ? t('pg_generating') : t('pg_send')}
          </button>
        </div>
      </form>
    </div>
  );
}
