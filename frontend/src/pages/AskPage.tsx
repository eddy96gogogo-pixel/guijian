import { useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { askQuestion, type AskResponse } from "../api";

interface Turn {
  question: string;
  response?: AskResponse;
  error?: string;
}

export default function AskPage() {
  const [question, setQuestion] = useState("");
  const [turns, setTurns] = useState<Turn[]>([]);

  const ask = useMutation({
    mutationFn: askQuestion,
    onMutate: (q) => {
      setTurns((prev) => [...prev, { question: q }]);
    },
    onSuccess: (response, q) => {
      setTurns((prev) => prev.map((t) => (t.question === q ? { ...t, response } : t)));
    },
    onError: (err, q) => {
      setTurns((prev) => prev.map((t) => (t.question === q ? { ...t, error: String(err) } : t)));
    },
  });

  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    const q = question.trim();
    if (!q || ask.isPending) return;
    setQuestion("");
    ask.mutate(q);
  };

  return (
    <div className="page">
      <header className="topbar"><h1>问答</h1></header>
      <section className="content">
        <div className="ask-shell">
          {turns.length === 0 && <p className="page-sub">问点关于你笔记的事，例如：我上周说过关于发布计划的想法？</p>}
          <div className="ask-thread">
            {turns.map((turn, i) => (
              <div key={i} className="ask-thread">
                <div className="bubble-user">{turn.question}</div>
                {turn.error && <div className="agent-answer muted">查询失败：{turn.error}</div>}
                {turn.response && (
                  <div className="agent-answer">
                    <p style={{ margin: 0 }}>{turn.response.answer}</p>
                    {turn.response.citations.length > 0 && (
                      <div className="row" style={{ marginTop: 8 }}>
                        {turn.response.citations.map((c, idx) => (
                          <Link key={idx} className="tag" to={`/notes/${c.note_id}`}>
                            ▸ 引用 #{c.note_id}{c.time ? ` · ${c.time}` : ""}
                          </Link>
                        ))}
                      </div>
                    )}
                  </div>
                )}
              </div>
            ))}
          </div>
          <form className="ask-form" onSubmit={submit}>
            <input
              placeholder="问点关于你笔记的事…"
              value={question}
              onChange={(e) => setQuestion(e.target.value)}
            />
            <button className="btn btn-primary" type="submit" disabled={ask.isPending}>提问</button>
          </form>
        </div>
      </section>
    </div>
  );
}
