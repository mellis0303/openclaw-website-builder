type ConversationMessage = {
  id: string;
  direction: "inbound" | "outbound";
  channel: string;
  subject?: string | null;
  body: string;
  classification?: string | null;
  created_at?: string | null;
};

type ConversationThreadProps = {
  messages: ConversationMessage[];
};

export default function ConversationThread({ messages }: ConversationThreadProps) {
  if (!messages.length) {
    return (
      <div className="card">
        <h3>Messages Sent/Received</h3>
        <p style={{ color: "#5a6887", margin: 0 }}>
          No messages recorded yet.
        </p>
      </div>
    );
  }

  return (
    <div className="card">
      <h3>Messages Sent/Received</h3>
      <div className="thread">
        {messages.map((message) => (
          <div key={message.id} className={`bubble ${message.direction}`}>
            <div style={{ fontSize: "0.78rem", color: "#5a6887" }}>
              {message.direction.toUpperCase()} · {message.channel}
              {message.classification ? ` · ${message.classification}` : ""}
              {message.created_at ? ` · ${new Date(message.created_at).toLocaleString()}` : ""}
            </div>
            {message.subject ? <div className="message-subject">{message.subject}</div> : null}
            <div>{message.body}</div>
          </div>
        ))}
      </div>
    </div>
  );
}
