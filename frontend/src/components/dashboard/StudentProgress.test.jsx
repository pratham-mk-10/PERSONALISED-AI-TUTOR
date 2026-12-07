import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import StudentProgress from "./StudentProgress";
import { getStudentDashboard } from "../../services/api";

vi.mock("../../services/api", () => ({ getStudentDashboard: vi.fn() }));

const populated = {
  student_id: "s1",
  summary: {
    answers: 4,
    accuracy: 50,
    topics_started: 2,
    topics_completed: 1,
    descriptive_attempts: 1,
    avg_descriptive_score: 6.5,
  },
  topics: [
    { topic: "Laws of Reflection", answers: 4, correct: 2, accuracy: 50, descriptive_attempts: 1,
      avg_descriptive_score: 6.5, status: "completed" },
  ],
  daily: [
    { date: "2026-12-06", answers: 2, correct: 1, accuracy: 50 },
    { date: "2026-12-07", answers: 2, correct: 1, accuracy: 50 },
  ],
  top_misconceptions: [{ tag: "real_virtual_confusion", title: "Real vs Virtual Confusion", count: 2 }],
  recent_descriptive: [{ topic: "Laws of Reflection", weighted_score: 6.5, tag: null, created_at: "2026-12-07T10:00:00Z" }],
};

describe("StudentProgress", () => {
  beforeEach(() => {
    getStudentDashboard.mockReset();
  });

  it("shows the empty state when there are no answers", async () => {
    getStudentDashboard.mockResolvedValue({
      summary: { answers: 0, accuracy: null, topics_started: 0, topics_completed: 0,
        descriptive_attempts: 0, avg_descriptive_score: null },
      topics: [], daily: [], top_misconceptions: [], recent_descriptive: [],
    });
    render(<StudentProgress studentId="s1" onBack={() => {}} />);
    expect(await screen.findByText(/No answers yet/i)).toBeTruthy();
  });

  it("shows summary, misconception and topic data", async () => {
    getStudentDashboard.mockResolvedValue(populated);
    render(<StudentProgress studentId="s1" onBack={() => {}} />);
    await waitFor(() => expect(screen.getByText("Questions answered")).toBeTruthy());
    expect(screen.getByText("Real vs Virtual Confusion")).toBeTruthy();
    expect(screen.getAllByText("Laws of Reflection").length).toBeGreaterThan(0);
    expect(screen.getAllByText("6.5 / 10").length).toBeGreaterThan(0);
  });

  it("shows an error when the request fails", async () => {
    getStudentDashboard.mockRejectedValue(new Error("Failed to load progress (500)"));
    render(<StudentProgress studentId="s1" onBack={() => {}} />);
    expect(await screen.findByText(/Failed to load progress/)).toBeTruthy();
  });
});
