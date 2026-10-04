import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import QualityView from "./QualityView";
import { callsTo, mockApi } from "./test/api";

describe("QualityView profiles", () => {
  it.each(["proxy-qwen-122b", "proxy-qwen-397b"])(
    "requests the exact %s report without reusing other model metrics",
    async (profile) => {
      const fetchMock = mockApi({
        "GET /documents": [],
        "GET /evaluation": { available: false },
      });
      render(<QualityView onOpen={vi.fn()} />);
      const select = await screen.findByRole("combobox", {
        name: "Профиль обработки",
      });
      await waitFor(() => expect(select).toBeEnabled());
      await userEvent.selectOptions(select, profile);
      await waitFor(() =>
        expect(
          callsTo(fetchMock, "/evaluation")
            .at(-1)
            ?.url.searchParams.get("profile"),
        ).toBe(profile),
      );
      await waitFor(() => expect(select).toBeEnabled());
      expect(
        screen.getByRole("button", { name: "Скачать JSON" }),
      ).toBeDisabled();
      expect(select).toHaveValue(profile);
    },
  );
});
