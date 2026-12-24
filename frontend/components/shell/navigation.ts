import { Blocks, Gauge, Library, MessageSquareText, ScanSearch, Search, SlidersHorizontal, Weight } from "lucide-react";
export const NAVIGATION = [
  { key: "home", href: "/home", icon: Gauge }, { key: "workspace", href: "/workspace", icon: MessageSquareText },
  { key: "knowledge", href: "/knowledge", icon: Library }, { key: "find", href: "/search", icon: Search }, { key: "research", href: "/research", icon: ScanSearch },
  { key: "evaluation", href: "/evaluation", icon: Weight }, { key: "integrations", href: "/integrations", icon: Blocks },
  { key: "settings", href: "/settings", icon: SlidersHorizontal },
] as const;
