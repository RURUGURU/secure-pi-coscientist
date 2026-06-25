export function StatusPill({ tone = "neutral", children }) {
  return <span className={`status-pill ${tone}`}>{children}</span>;
}

export function IconBadge({ icon: Icon, tone = "neutral" }) {
  return (
    <span className={`icon-badge ${tone}`}>
      <Icon size={16} strokeWidth={2.2} />
    </span>
  );
}
