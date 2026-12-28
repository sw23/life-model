export interface Request {
  id: number;
  method: string;
  arguments: string;
}

export type Response =
  | { type: "progress"; message: string }
  | { type: "ready" }
  | { type: "failed"; message: string }
  | { type: "reply"; id: number; reply: string };
