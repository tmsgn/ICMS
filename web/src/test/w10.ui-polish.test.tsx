import React, { useState } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { ExamHallsPanel, formatRoomTypeLabel } from "../components/exam/ExamHallsPanel";
import { ExamInvigilatorPicker } from "../components/exam/ExamInvigilatorPicker";
import { setToken } from "../api/client";

describe("W10: Exam UI polish regressions", () => {
  beforeEach(() => {
    window.sessionStorage.clear();
    setToken("officer-token");
    vi.restoreAllMocks();
  });

  it("ExamInvigilatorPicker renders inline suggestions when focused/typing, supports click selection, and Escape dismisses list without closing parent modal", async () => {
    const onModalClose = vi.fn();
    function Harness() {
      const [selected, setSelected] = useState<string[]>([]);
      return (
        <div
          role="dialog"
          onKeyDown={(e) => {
            if (e.key === "Escape") onModalClose();
          }}
        >
          <ExamInvigilatorPicker
            availableNames={["Dr. Abebe Kebede", "Ato Bekele Tadesse", "W/ro Chaltu Alemu"]}
            selected={selected}
            onChange={setSelected}
          />
          <div data-testid="selected-out">{selected.join(",")}</div>
        </div>
      );
    }

    const user = userEvent.setup();
    render(<Harness />);

    const input = screen.getByRole("combobox", { name: /invigilators/i });
    await user.click(input);

    const listbox = await screen.findByRole("listbox", { name: /matching invigilators/i });
    expect(listbox.style.position).not.toBe("absolute");
    expect(within(listbox).getAllByRole("option")).toHaveLength(3);

    // Filter by typing and click option
    await user.type(input, "bekele");
    const opt = within(listbox).getByRole("option", { name: /Ato Bekele Tadesse/i });
    await user.click(opt);
    expect(screen.getByTestId("selected-out")).toHaveTextContent("Ato Bekele Tadesse");
    expect(onModalClose).not.toHaveBeenCalled();

    // Escape closes suggestions without bubbling to close modal
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("listbox", { name: /matching invigilators/i })).not.toBeInTheDocument();
    expect(onModalClose).not.toHaveBeenCalled();
  });

  it("ExamHallsPanel formats snake_case room types into clean Title Case labels", async () => {
    expect(formatRoomTypeLabel("lecture_hall")).toBe("Lecture Hall");
    expect(formatRoomTypeLabel("advanced_programming_lab")).toBe("Advanced Programming Lab");
    expect(formatRoomTypeLabel("audiovisual_lab")).toBe("Audiovisual Lab");
    expect(formatRoomTypeLabel("computing_lab")).toBe("Computing Lab");

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.endsWith("/timetable/terms/9/rooms")) {
        return new Response(
          JSON.stringify([
            {
              id: 1,
              code: "LAB-AP1",
              building: "Block 10",
              capacity: 40,
              room_type: "advanced_programming_lab",
              display_name: "LAB-AP1",
            },
            {
              id: 2,
              code: "LAB-AV2",
              building: "Block 11",
              capacity: 35,
              room_type: "audiovisual_lab",
              display_name: "LAB-AV2",
            },
            {
              id: 3,
              code: "LAB-C3",
              building: "Block 12",
              capacity: 50,
              room_type: "computing_lab",
              display_name: "LAB-C3",
            },
          ]),
          { status: 200 }
        );
      }
      return new Response(JSON.stringify({ detail: "Not found" }), { status: 404 });
    });

    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qc}>
        <ExamHallsPanel termId={9} />
      </QueryClientProvider>
    );

    const panel = await screen.findByTestId("exam-halls-panel");
    expect(await within(panel).findByText("Advanced Programming Lab")).toBeInTheDocument();
    expect(within(panel).getByText("Audiovisual Lab")).toBeInTheDocument();
    expect(within(panel).getByText("Computing Lab")).toBeInTheDocument();
    expect(panel).not.toHaveTextContent("advanced_programming_lab");
    expect(panel).not.toHaveTextContent("audiovisual_lab");
    expect(panel).not.toHaveTextContent("computing_lab");
  });
});
