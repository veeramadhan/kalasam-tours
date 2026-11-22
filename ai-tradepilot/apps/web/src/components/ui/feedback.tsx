"use client";

import { createContext, useContext, useEffect, useRef, useState, type ComponentProps, type ReactNode } from "react";

const FeedbackContext = createContext<(message: string) => void>(() => undefined);

export function FeedbackProvider({ children }: { children: ReactNode }) {
  const [feedback, setFeedback] = useState<{ message: string }>();
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  useEffect(() => () => clearTimeout(timer.current), []);

  function notify(message: string) {
    clearTimeout(timer.current);
    setFeedback({ message });
    timer.current = setTimeout(() => setFeedback(undefined), 5500);
  }

  return (
    <FeedbackContext.Provider value={notify}>
      {children}
      <div className="feedback-region" role="status" aria-atomic="true">
        {feedback && <div className="toast show">{feedback.message}</div>}
      </div>
    </FeedbackContext.Provider>
  );
}

export function useFeedback() {
  return useContext(FeedbackContext);
}

export function DemoButton({ message, ...props }: Omit<ComponentProps<"button">, "onClick"> & { message: string }) {
  const notify = useFeedback();
  return <button {...props} type="button" onClick={() => notify(message)} />;
}
