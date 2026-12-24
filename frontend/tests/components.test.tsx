import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { NextIntlClientProvider } from "next-intl";
import type { ReactNode } from "react";
import { describe, expect, it, vi } from "vitest";
import { SampleDocuments } from "@/app/(app)/knowledge/sample";
import { SampleWorkspace } from "@/app/(app)/workspace/sample";
import { SignInForm } from "@/app/sign-in/form";
import { AnswerWithMargin } from "@/components/evidence/answer";
import { BarChart } from "@/components/ui/charts";
import { Figure } from "@/components/ui/data";
import { Providers } from "@/components/ui/providers";
import messages from "@/messages/en.json";
import { getSamples } from "@/samples";

const { answer, documents } = await getSamples("en");

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn(), refresh: vi.fn() }), usePathname: () => "/knowledge" }));
const show = (ui: ReactNode) => { render(<NextIntlClientProvider locale="en" timeZone="UTC" messages={messages}><Providers dir="ltr">{ui}</Providers></NextIntlClientProvider>); return userEvent.setup(); };

describe("evidence", () => {
  it("links a claim and its source in both directions", async () => {
    const user = show(<AnswerWithMargin answer={answer} />), margin = within(screen.getByRole("complementary", { name: "Evidence" }));
    const claim = screen.getByRole("button", { name: /costs 4%.*Source 2: Supported/ }), source = margin.getByRole("button", { name: /Rozwiązanie umowy/ });
    await user.click(claim); expect(source).toHaveAttribute("aria-pressed", "true");
    await user.click(margin.getByRole("button", { name: /Jede Partei/ }));
    expect(claim).toHaveAttribute("aria-pressed", "false"); expect(screen.getByRole("button", { name: /90 days/ })).toHaveAttribute("aria-pressed", "true");
  });
  it("states an unsupported verdict in words", () => { show(<AnswerWithMargin answer={answer} />); expect(screen.getByRole("button", { name: /fee is waived.*Not supported/ })).toBeInTheDocument(); });
  it("marks quotes with their own language", () => { show(<AnswerWithMargin answer={answer} />); expect(screen.getByText(/Jede Partei/).parentElement).toHaveAttribute("lang", "de"); });
  it("shows a claim whose source is missing as plain text, not as a citation", () => {
    show(<AnswerWithMargin answer={{ ...answer, sources: [], paragraphs: [[{ text: "Orphan claim.", sourceId: "gone" }]] }} />);
    expect(screen.getByText("Orphan claim.")).toBeInTheDocument(); expect(screen.queryByRole("button", { name: /Orphan/ })).toBeNull();
  });
});
describe("knowledge", () => {
  it("filters, counts, shows an empty result and recovers", async () => {
    const user = show(<SampleDocuments documents={documents} />), box = screen.getByRole("searchbox");
    await user.type(box, "NORDWIND"); expect(screen.getByText("1 document")).toBeInTheDocument();
    await user.type(box, "zzz"); expect(screen.getByText("No matching documents")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Clear filters" })); expect(screen.getByText("8 documents")).toBeInTheDocument();
  });
  it("asks before deleting, names the document and changes nothing in preview", async () => {
    const user = show(<SampleDocuments documents={documents} />);
    await user.click(screen.getByRole("button", { name: "Actions for Returns policy.pdf" })); await user.click(await screen.findByRole("menuitem", { name: "Delete" }));
    const dialog = await screen.findByRole("dialog", { name: "Delete Returns policy.pdf?" });
    await user.click(within(dialog).getByRole("button", { name: "Delete" }));
    expect(await screen.findAllByText("This is a preview. Nothing was changed.")).not.toHaveLength(0); expect(screen.getByText("8 documents")).toBeInTheDocument();
  });
});
describe("notifications", () => {
  it("shows a repeated message once", async () => {
    const user = show(<SampleWorkspace answer={answer} />), box = screen.getByRole("textbox");
    await user.type(box, "merhaba{Enter}"); await user.type(box, "{Enter}{Enter}");
    expect(document.querySelectorAll("[data-radix-collection-item]")).toHaveLength(1);
    expect(screen.getAllByText("The assistant is not connected yet. Answers arrive in phase 8.").length).toBeGreaterThan(0);
  });
});
describe("sign-in", () => {
  it("explains each mistake and moves focus to the first", async () => {
    const user = show(<SignInForm connected />); await user.click(screen.getByRole("button", { name: "Sign in" }));
    expect(screen.getByLabelText("Email")).toHaveFocus(); expect(screen.getByLabelText("Email")).toHaveAccessibleDescription(/name@company.com/); expect(screen.getByLabelText("Password")).toBeInvalid();
  });
  it("says that a server is needed when there is none", () => {
    show(<SignInForm connected={false} />);
    expect(screen.getByText(/needs the full version/)).toBeInTheDocument(); expect(screen.queryByLabelText("Password")).toBeNull();
  });
  it.each([
    [401, "wrong_credentials", null, "The email or password is not correct."],
    [429, "too_many_requests", "700", "Too many attempts. Try again in 12 min."],
    [502, null, null, "This did not work. Try again."],
  ])("explains answer %s", async (status, code, wait, text) => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response(code ? JSON.stringify({ code }) : "<html>", { status, headers: wait ? { "retry-after": wait } : {} })));
    const user = show(<SignInForm connected />); await user.type(screen.getByLabelText("Email"), "a@b.co"); await user.type(screen.getByLabelText("Password"), "x"); await user.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByText(text)).toBeInTheDocument(); expect(screen.getByRole("button", { name: "Sign in" })).toBeEnabled(); vi.unstubAllGlobals();
  });
});
describe("data", () => {
  it("shows missing figures as missing, never as zero", () => { show(<dl><Figure label="Answer time" period="Last 14 days" value={null} empty="No data yet" /></dl>); expect(screen.getByRole("definition")).toHaveTextContent(/^No data yet$/); });
  it("gives every chart a table with the same values", () => { show(<BarChart title="Questions" data={[{ date: "2026-12-01", value: 7 }]} />); expect(within(screen.getByRole("table", { name: "Questions" })).getByRole("cell", { name: "7" })).toBeInTheDocument(); });
  it("survives an empty series", () => { show(<BarChart title="Questions" data={[]} />); expect(screen.getByRole("table", { name: "Questions" })).toBeInTheDocument(); });
});
