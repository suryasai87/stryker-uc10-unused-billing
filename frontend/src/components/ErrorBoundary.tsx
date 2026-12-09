import { Component, type ErrorInfo, type ReactNode } from "react";

export class ErrorBoundary extends Component<{ children: ReactNode; label?: string }, { error: Error | null }> {
  state = { error: null as Error | null };
  static getDerivedStateFromError(error: Error) { return { error }; }
  componentDidCatch(error: Error, info: ErrorInfo) { console.warn("UI error", error, info.componentStack); }
  render() {
    if (this.state.error) {
      return (
        <div role="alert" className="m-4 rounded-xl border border-destructive/40 bg-destructive/10 p-4">
          <div className="font-semibold">{this.props.label ?? "This view"} hit a problem and was isolated.</div>
          <div className="mt-1 text-ui-sm text-muted-foreground">{this.state.error.message}</div>
          <button className="mt-3 rounded-lg border border-border px-3 py-1 text-ui-sm" onClick={() => this.setState({ error: null })}>Try again</button>
        </div>
      );
    }
    return this.props.children;
  }
}
