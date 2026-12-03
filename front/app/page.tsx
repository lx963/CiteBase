"use client";

import { type FormEvent, useEffect, useRef, useState } from "react";

const travelMaterials = ["出差审批单", "行程单和交通票据", "住宿发票"];
const sampleDocuments = [
  { name: "报销管理办法.pdf", excerpt: "报销时应提交与费用对应的票据和审批材料。" },
  { name: "差旅报销流程.docx", excerpt: `差旅报销需提交${travelMaterials.join("、")}。` },
  { name: "常见问题.md", excerpt: "差旅报销需要哪些材料？可查阅《差旅报销流程》。" },
];
const sampleQuestion = "差旅报销需要提交哪些材料？";
const citedDocument = sampleDocuments[1];

type Turn = { question: string; answer: string };
type SampleDocument = (typeof sampleDocuments)[number];

async function post<T>(path: string, body: object, signal: AbortSignal): Promise<T> {
  const response = await fetch(`/api${path}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
    signal,
  });
  if (!response.ok) {
    const error = await response.json().catch(() => null);
    if (typeof error?.detail === "string") {
      throw new Error(response.status === 404 ? "会话已失效，请新建对话后重试。" : error.detail);
    }
    throw new Error("问答服务暂时无法响应，请检查后端后重试。");
  }
  return response.json() as Promise<T>;
}

export default function Home() {
  const [showSample, setShowSample] = useState(true);
  const [turns, setTurns] = useState<Turn[]>([]);
  const [draft, setDraft] = useState("");
  const [pendingQuestion, setPendingQuestion] = useState("");
  const [error, setError] = useState("");
  const [preview, setPreview] = useState<SampleDocument | null>(null);
  const sessionId = useRef<string | null>(null);
  const request = useRef<AbortController | null>(null);
  const input = useRef<HTMLInputElement>(null);
  const transcript = useRef<HTMLDivElement>(null);
  const dialog = useRef<HTMLDialogElement>(null);

  useEffect(() => {
    const area = transcript.current;
    if (area && !showSample) area.scrollTop = area.scrollHeight;
  }, [showSample, turns, pendingQuestion, error]);

  useEffect(() => {
    if (preview && !dialog.current?.open) dialog.current?.showModal();
  }, [preview]);

  function startConversation() {
    request.current?.abort();
    request.current = null;
    sessionId.current = null;
    setShowSample(false);
    setTurns([]);
    setDraft("");
    setPendingQuestion("");
    setError("");
    input.current?.focus();
  }

  async function sendQuestion(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const question = draft.trim();
    if (!question || request.current) return;

    const controller = new AbortController();
    request.current = controller;
    setShowSample(false);
    setPendingQuestion(question);
    setError("");

    try {
      if (!sessionId.current) {
        const session = await post<{ session_id: string }>("/sessions", {}, controller.signal);
        if (controller.signal.aborted) return;
        sessionId.current = session.session_id;
      }
      const turn = await post<Turn>(
        `/sessions/${encodeURIComponent(sessionId.current)}/questions`,
        { question },
        controller.signal,
      );
      if (controller.signal.aborted) return;
      setTurns((previous) => [...previous, turn]);
      setDraft("");
    } catch (failure) {
      if (controller.signal.aborted) return;
      setError(failure instanceof TypeError
        ? "无法连接问答服务，请检查连接后重试。"
        : failure instanceof Error ? failure.message : "发送失败，请重试。");
    } finally {
      if (request.current === controller) {
        request.current = null;
        setPendingQuestion("");
        input.current?.focus();
      }
    }
  }

  return (
    <div className="workspace">
      <aside className="sidebar" aria-labelledby="library-title">
        <header className="panel-header">
          <h2 id="library-title">知识库</h2>
        </header>

        <div className="sidebar-actions">
          <button type="button" className="button primary new-chat" onClick={startConversation}>
            <span className="plus-icon" aria-hidden="true" />
            新建对话
          </button>
        </div>

        <section className="files" aria-labelledby="files-title">
          <div className="files-heading">
            <h3 id="files-title">文件</h3>
            <span>{sampleDocuments.length} 个</span>
          </div>
          <ul className="file-list">
            {sampleDocuments.map((document) => (
              <li key={document.name}>
                <button type="button" className="button file-button" onClick={() => setPreview(document)}>
                  <span className="file-icon-cell" aria-hidden="true">
                    <span className="file-icon" />
                  </span>
                  <span>{document.name}</span>
                </button>
              </li>
            ))}
          </ul>
        </section>
      </aside>

      <main className="chat" aria-labelledby="chat-title">
        <header className="panel-header">
          <h1 id="chat-title">对话</h1>
        </header>

        <div className="transcript" ref={transcript} role="log" aria-label="对话消息">
          {showSample && (
            <>
              <Question text={sampleQuestion} />
              <Answer>
                <p className="sample-lead">
                  差旅报销需要提供以下材料
                  <button type="button" className="citation-marker" aria-label="查看引用 1"
                    onClick={() => setPreview(citedDocument)}>[1]</button>
                </p>
                <ol className="materials">
                  {travelMaterials.map((item) => <li key={item}>{item}</li>)}
                </ol>
                <button type="button" className="button citation" onClick={() => setPreview(citedDocument)}>
                  [1]&nbsp; {citedDocument.name}
                </button>
              </Answer>
            </>
          )}
          {turns.map(({ question, answer }, index) => (
            <div key={index} className="turn">
              <Question text={question} />
              <Answer><p className="answer-text">{answer}</p></Answer>
            </div>
          ))}
          {pendingQuestion && (
            <>
              <Question text={pendingQuestion} />
              <Answer><p>正在生成回答…</p></Answer>
            </>
          )}
          {error && <p className="error" role="alert">{error}</p>}
          {!showSample && !turns.length && !pendingQuestion && !error && (
            <p className="empty">输入问题，开始对话。</p>
          )}
        </div>

        <form className="composer" onSubmit={sendQuestion}>
          <input ref={input} aria-label="问题" autoComplete="off" placeholder="输入你的问题…"
            value={draft} readOnly={Boolean(pendingQuestion)} onChange={(event) => setDraft(event.target.value)} />
          <button type="submit" className="button primary send" disabled={Boolean(pendingQuestion)}>
            发送 <span className="arrow-icon" aria-hidden="true" />
          </button>
        </form>
      </main>

      <dialog className="preview" ref={dialog} aria-labelledby="preview-title" onClose={() => setPreview(null)}>
        <h1 id="preview-title">{preview?.name}</h1>
        <p className="preview-label">示例文档摘录</p>
        <p>{preview?.excerpt}</p>
        <form method="dialog">
          <button type="submit" className="button primary preview-close" autoFocus>关闭</button>
        </form>
      </dialog>
    </div>
  );
}

function Question({ text }: { text: string }) {
  return (
    <div className="message question">
      <p className="speaker">你</p>
      <div className="bubble">{text}</div>
    </div>
  );
}

function Answer({ children }: { children: React.ReactNode }) {
  return (
    <div className="message answer">
      <p className="speaker">助手</p>
      <div className="bubble">{children}</div>
    </div>
  );
}
