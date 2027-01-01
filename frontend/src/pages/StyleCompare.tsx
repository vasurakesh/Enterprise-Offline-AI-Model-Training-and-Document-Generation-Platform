import { Checkbox, Empty, Select, Skeleton, Table, Tag, Typography } from "antd";
import { useState } from "react";
import { useSearchParams } from "react-router";
import { useRuleKinds, useStyles, useStyleVersion, type StyleRule, type StyleVersion } from "../api/styles";
import { LoadError, PageHeader } from "../components/common";

const parse = (value: string | null) => (value ?? "0:0").split(":").map(Number) as [number, number];

/** Two styles, or two versions of one, rule by rule. Both are in the address as profile:version. */
export function StyleComparePage() {
  const [address, setAddress] = useSearchParams();
  const [all, setAll] = useState(false);
  const styles = useStyles();
  const kinds = useRuleKinds();
  const a = useStyleVersion(...parse(address.get("a")));
  const b = useStyleVersion(...parse(address.get("b")));

  const options = (styles.data ?? []).flatMap((row) => [
    ...(row.approved ? [{ value: `${row.id}:${row.approved}`, label: `${row.name}, version ${row.approved}` }] : []),
    ...(row.draft ? [{ value: `${row.id}:${row.draft}`, label: `${row.name}, draft ${row.draft}` }] : []),
  ]);
  const pick = (side: "a" | "b", label: string, loaded?: StyleVersion) => (
    <Select
      style={{ minWidth: 240, flex: 1 }}
      aria-label={label}
      placeholder={label}
      value={address.get(side)}
      onChange={(value) => {
        const next = new URLSearchParams(address);
        next.set(side, value);
        setAddress(next, { replace: true });
      }}
      options={options}
      labelRender={({ label: text, value }) => text ?? (loaded ? `${loaded.profile_name}, version ${loaded.number}` : value)}
    />
  );
  const text = (rules: StyleRule[]) => (rules.length ? rules.map((rule) => <div key={rule.id}>{rule.text}</div>) : <Typography.Text type="secondary">No rule</Typography.Text>);
  const rows = (kinds.data ?? [])
    .map((kind) => {
      const of = (version?: StyleVersion) => version?.rules.filter((rule) => rule.kind === kind.key && rule.is_enabled) ?? [];
      const [left, right] = [of(a.data), of(b.data)];
      const same = JSON.stringify(left.map((rule) => rule.value)) === JSON.stringify(right.map((rule) => rule.value));
      return { key: kind.key, label: kind.label, left, right, same };
    })
    .filter((row) => row.left.length + row.right.length > 0);
  const shown = all ? rows : rows.filter((row) => !row.same);

  return (
    <div className="stack">
      <PageHeader title="Compare writing styles" note="Two styles, or two versions of one, rule by rule" />
      <div className="toolbar">
        {pick("a", "First style", a.data)}
        {pick("b", "Second style", b.data)}
      </div>
      <LoadError error={a.error ?? b.error ?? styles.error} retry={() => void Promise.all([a.refetch(), b.refetch()])} />
      {(a.isLoading || b.isLoading) && <Skeleton active />}
      {a.data && b.data ? (
        <>
          <Checkbox checked={all} onChange={(event) => setAll(event.target.checked)}>
            Also show the {rows.length - rows.filter((row) => !row.same).length} rules that are the same
          </Checkbox>
          <Table
            size="middle"
            dataSource={shown}
            pagination={false}
            scroll={{ x: 640 }}
            locale={{ emptyText: <Empty description="Both have the same rules" /> }}
            columns={[
              {
                title: "Rule",
                key: "label",
                width: "20%",
                render: (_, row) => (
                  <>
                    <strong>{row.label}</strong> {row.same && <Tag>Same</Tag>}
                  </>
                ),
              },
              { title: `${a.data.profile_name}, version ${a.data.number}`, key: "left", width: "40%", render: (_, row) => text(row.left) },
              { title: `${b.data.profile_name}, version ${b.data.number}`, key: "right", width: "40%", render: (_, row) => text(row.right) },
            ]}
          />
        </>
      ) : (
        !a.isLoading && !b.isLoading && <Empty description="Choose two writing styles" />
      )}
    </div>
  );
}
