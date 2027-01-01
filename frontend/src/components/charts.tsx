"use client";

import { useState } from "react";
import { Area, AreaChart, Bar, BarChart, CartesianGrid, LabelList, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";

import { Panel } from "@/components/common";
import { Button } from "@/components/ui/button";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";

export type Point = { name: string; value: number };

const ink = { fill: "var(--muted-foreground)", fontSize: 12 };
const tooltip = {
  contentStyle: { background: "var(--popover)", border: "1px solid var(--border)", borderRadius: 8, fontSize: 13 },
  labelStyle: { color: "var(--muted-foreground)" },
  itemStyle: { color: "var(--foreground)" },
};

/** One measure, one hue. Every chart can be read as a table too. */
export function ChartPanel({ title, unit, data, kind, empty }: { title: string; unit: string; data: Point[]; kind: "area" | "columns" | "bars"; empty: string }) {
  const [table, setTable] = useState(false);
  const blank = data.every((d) => d.value === 0);
  const common = { data, margin: { top: 16, right: 12, bottom: 0, left: 0 } };
  return (
    <Panel title={title} action={!blank && <Button size="xs" variant="ghost" aria-pressed={table} onClick={() => setTable(!table)}>{table ? "Show chart" : "Show table"}</Button>}>
      {blank ? (
        <p className="grid h-56 place-items-center text-center text-sm text-muted-foreground">{empty}</p>
      ) : table ? (
        <div className="h-56 overflow-y-auto">
          <Table>
            <TableHeader><TableRow><TableHead>{kind === "area" ? "Day" : "Group"}</TableHead><TableHead className="text-right">{unit}</TableHead></TableRow></TableHeader>
            <TableBody>{data.map((d) => <TableRow key={d.name}><TableCell>{d.name}</TableCell><TableCell className="text-right tabular-nums">{d.value}</TableCell></TableRow>)}</TableBody>
          </Table>
        </div>
      ) : (
        <div className="h-56" role="img" aria-label={`${title}. Use “Show table” for the numbers.`}>
          <ResponsiveContainer width="100%" height="100%">
            {kind === "area" ? (
              <AreaChart {...common}>
                <CartesianGrid vertical={false} stroke="var(--border)" />
                <XAxis dataKey="name" tick={ink} tickLine={false} axisLine={false} minTickGap={32} />
                <YAxis allowDecimals={false} width={32} tick={ink} tickLine={false} axisLine={false} />
                <Tooltip {...tooltip} cursor={{ stroke: "var(--muted-foreground)" }} />
                <Area name={unit} dataKey="value" type="linear" stroke="var(--chart)" strokeWidth={2} fill="var(--chart)" fillOpacity={0.12} activeDot={{ r: 4 }} isAnimationActive={false} />
              </AreaChart>
            ) : kind === "columns" ? (
              <BarChart {...common}>
                <XAxis dataKey="name" tick={ink} tickLine={false} axisLine={{ stroke: "var(--border)" }} />
                <YAxis hide allowDecimals={false} />
                <Tooltip {...tooltip} cursor={{ fill: "var(--muted)" }} />
                <Bar name={unit} dataKey="value" fill="var(--chart)" radius={[4, 4, 0, 0]} maxBarSize={36} isAnimationActive={false}>
                  <LabelList dataKey="value" position="top" fill="var(--foreground)" fontSize={12} />
                </Bar>
              </BarChart>
            ) : (
              <BarChart {...common} layout="vertical" margin={{ top: 0, right: 32, bottom: 0, left: 0 }}>
                <XAxis type="number" hide allowDecimals={false} />
                <YAxis type="category" dataKey="name" width={120} tick={ink} tickLine={false} axisLine={false} interval={0} />
                <Tooltip {...tooltip} cursor={{ fill: "var(--muted)" }} />
                <Bar name={unit} dataKey="value" fill="var(--chart)" radius={[0, 4, 4, 0]} maxBarSize={14} isAnimationActive={false}>
                  <LabelList dataKey="value" position="right" fill="var(--foreground)" fontSize={12} />
                </Bar>
              </BarChart>
            )}
          </ResponsiveContainer>
        </div>
      )}
    </Panel>
  );
}
