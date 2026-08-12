"use client";

import {
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import { sessionPerformance } from "@/data/analytics-data";

export default function SessionPerformanceChart() {
  return (
    <section className="rounded-[22px] border border-[#1d2c45] bg-[#0c1628] p-4">
      <div className="mb-4">
        <h2 className="text-base font-bold text-white">
          Trading Sessions
        </h2>

        <p className="mt-1 text-xs text-[#8294af]">
          Compare AI performance across market sessions.
        </p>
      </div>

      <div className="h-[240px] w-full">
        <ResponsiveContainer width="100%" height="100%">
          <BarChart
            data={sessionPerformance}
            margin={{
              top: 10,
              right: 5,
              left: -20,
              bottom: 5,
            }}
          >
            <CartesianGrid
              stroke="#1d2c45"
              strokeDasharray="4 4"
              vertical={false}
            />

            <XAxis
              dataKey="session"
              axisLine={false}
              tickLine={false}
              interval={0}
              tick={{
                fill: "#8294af",
                fontSize: 9,
              }}
            />

            <YAxis
              axisLine={false}
              tickLine={false}
              tick={{
                fill: "#8294af",
                fontSize: 10,
              }}
              tickFormatter={(value: number) =>
                `$${Math.round(value / 1000)}k`
              }
            />

            <Tooltip
              cursor={{
                fill: "rgba(29, 44, 69, 0.35)",
              }}
              contentStyle={{
                backgroundColor: "#07111f",
                border: "1px solid #1d2c45",
                borderRadius: "12px",
                fontSize: "12px",
              }}
              labelStyle={{
                color: "#ffffff",
                fontWeight: 700,
                marginBottom: "6px",
              }}
              itemStyle={{
                color: "#4f8cff",
              }}
            />

            <Bar
              dataKey="netPnl"
              name="Net P&L"
              fill="#4f8cff"
              radius={[8, 8, 0, 0]}
              barSize={34}
            />
          </BarChart>
        </ResponsiveContainer>
      </div>

      <div className="mt-4 grid grid-cols-2 gap-3 border-t border-[#1d2c45] pt-4">
        {sessionPerformance.map((session) => (
          <article
            key={session.session}
            className="rounded-2xl border border-[#1d2c45] bg-[#091323] p-3"
          >
            <p className="truncate text-xs font-semibold text-white">
              {session.session}
            </p>

            <p className="mt-3 text-lg font-bold text-[#4f8cff]">
              {session.winRate.toFixed(1)}%
            </p>

            <p className="mt-1 text-[10px] text-[#8294af]">
              Win rate
            </p>

            <div className="mt-3 flex items-center justify-between border-t border-[#1d2c45] pt-3">
              <span className="text-[10px] text-[#8294af]">
                {session.trades} trades
              </span>

              <span className="text-xs font-bold text-[#00d9b5]">
                +${session.netPnl.toLocaleString()}
              </span>
            </div>
          </article>
        ))}
      </div>
    </section>
  );
}