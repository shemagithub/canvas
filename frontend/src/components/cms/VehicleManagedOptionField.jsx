import { useCallback, useEffect, useMemo, useState } from "react";
import { createPortal } from "react-dom";
import api, { formatAxiosError } from "@/lib/api";
import { useConfirm } from "@/contexts/ConfirmDialogContext";
import { PencilSimple, Plus, Trash, X } from "@phosphor-icons/react";
import { toast } from "sonner";

function normalizeList(items) {
  const seen = new Set();
  const out = [];
  for (const raw of items || []) {
    const label = String(raw || "").trim();
    if (!label) continue;
    const key = label.toLowerCase();
    if (seen.has(key)) continue;
    seen.add(key);
    out.push(label);
  }
  return out.sort((a, b) => a.localeCompare(b, undefined, { sensitivity: "base" }));
}

/**
 * Admin vehicle form field: pick from saved options, add new ones, or manage (rename/delete).
 */
export default function VehicleManagedOptionField({
  value,
  onChange,
  testId = "vehicle-option",
  required = false,
  getUrl,
  putUrl,
  optionKey,
  defaultOptions,
  labels,
}) {
  const confirm = useConfirm();
  const [options, setOptions] = useState(defaultOptions);
  const [usage, setUsage] = useState({});
  const [loading, setLoading] = useState(true);
  const [newValue, setNewValue] = useState("");
  const [manageOpen, setManageOpen] = useState(false);
  const [saving, setSaving] = useState(false);
  const [editing, setEditing] = useState(null);
  const [editValue, setEditValue] = useState("");
  const [reassignMap, setReassignMap] = useState({});

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const { data } = await api.get(getUrl);
      const list = data?.[optionKey];
      setOptions(normalizeList(list?.length ? list : defaultOptions));
      setUsage(data?.usage && typeof data.usage === "object" ? data.usage : {});
    } catch (err) {
      toast.error(formatAxiosError(err));
      setOptions(defaultOptions);
    } finally {
      setLoading(false);
    }
  }, [getUrl, optionKey, defaultOptions]);

  useEffect(() => {
    load();
  }, [load]);

  const selectOptions = useMemo(() => {
    return normalizeList([...options, value].filter(Boolean));
  }, [options, value]);

  const persistOptions = async (nextOptions, rename = null) => {
    setSaving(true);
    try {
      const { data } = await api.put(putUrl, {
        [optionKey]: nextOptions,
        ...(rename && Object.keys(rename).length ? { rename } : {}),
      });
      const merged = normalizeList(data?.[optionKey]?.length ? data[optionKey] : nextOptions);
      setOptions(merged);
      setUsage(data?.usage && typeof data.usage === "object" ? data.usage : {});
      return merged;
    } catch (err) {
      toast.error(formatAxiosError(err));
      return null;
    } finally {
      setSaving(false);
    }
  };

  const addOption = async () => {
    const label = newValue.trim();
    if (!label) return;
    if (selectOptions.some((c) => c.toLowerCase() === label.toLowerCase())) {
      onChange(label);
      setNewValue("");
      toast.message(`${labels.optionSingular} already exists — selected it for this vehicle.`);
      return;
    }
    const next = normalizeList([...options, label]);
    const saved = await persistOptions(next);
    if (saved) {
      onChange(label);
      setNewValue("");
      toast.success(`Added ${labels.optionSingular} “${label}”`);
    }
  };

  const startEdit = (item) => {
    setEditing(item);
    setEditValue(item);
  };

  const cancelEdit = () => {
    setEditing(null);
    setEditValue("");
  };

  const saveEdit = async () => {
    const from = editing;
    const to = editValue.trim();
    if (!from || !to) return;
    if (from.toLowerCase() === to.toLowerCase()) {
      cancelEdit();
      return;
    }
    if (options.some((c) => c !== from && c.toLowerCase() === to.toLowerCase())) {
      toast.error(`Another ${labels.optionSingular} already uses that name.`);
      return;
    }
    const next = normalizeList(options.map((c) => (c === from ? to : c)));
    const saved = await persistOptions(next, { [from]: to });
    if (saved) {
      if ((value || "").toLowerCase() === from.toLowerCase()) onChange(to);
      cancelEdit();
      toast.success(`Renamed “${from}” to “${to}”`);
    }
  };

  const deleteOption = async (item) => {
    const count = usage[item] || 0;
    if (count > 0) {
      const target = (reassignMap[item] || "").trim();
      if (!target || target.toLowerCase() === item.toLowerCase()) {
        toast.error(`Choose a ${labels.optionSingular} to reassign vehicles to.`);
        return;
      }
      if (
        !(await confirm({
          title: `Delete ${labels.optionSingular}`,
          message: `Reassign ${count} vehicle(s) from “${item}” to “${target}” and remove “${item}”?`,
          confirmLabel: "Reassign & delete",
        }))
      ) {
        return;
      }
      const next = normalizeList(options.filter((c) => c !== item));
      const saved = await persistOptions(next, { [item]: target });
      if (saved) {
        if ((value || "").toLowerCase() === item.toLowerCase()) onChange(target);
        setReassignMap((prev) => {
          const nextMap = { ...prev };
          delete nextMap[item];
          return nextMap;
        });
        toast.success(`Deleted “${item}”`);
      }
      return;
    }
    if (
      !(await confirm({
        title: `Delete ${labels.optionSingular}`,
        message: `Remove “${item}” from the list?`,
        confirmLabel: "Delete",
      }))
    ) {
      return;
    }
    const next = normalizeList(options.filter((c) => c !== item));
    const saved = await persistOptions(next);
    if (saved) {
      if ((value || "").toLowerCase() === item.toLowerCase()) onChange("");
      toast.success(`Deleted “${item}”`);
    }
  };

  return (
    <div className="space-y-2" data-testid={testId}>
      <div className="flex flex-col gap-2 sm:flex-row sm:items-center">
        <select
          value={value ?? ""}
          onChange={(e) => onChange(e.target.value)}
          className="w-full flex-1 rounded-sm border border-neutral-300 bg-white px-3 py-2 text-sm focus:border-[#E60000] focus:outline-none"
          disabled={loading || saving}
          required={required}
          data-testid={`${testId}-select`}
        >
          <option value="">{labels.selectPlaceholder}</option>
          {selectOptions.map((opt) => (
            <option key={opt} value={opt}>
              {opt}
            </option>
          ))}
        </select>
        <button
          type="button"
          onClick={() => setManageOpen(true)}
          className="shrink-0 rounded-sm border border-neutral-300 bg-white px-3 py-2 text-[10px] font-semibold uppercase tracking-wider text-neutral-700 hover:bg-neutral-50"
          disabled={loading}
          data-testid={`${testId}-manage`}
        >
          {labels.manageButton}
        </button>
      </div>

      <div className="flex gap-2">
        <input
          type="text"
          value={newValue}
          onChange={(e) => setNewValue(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter") {
              e.preventDefault();
              addOption();
            }
          }}
          placeholder={labels.newPlaceholder}
          className="min-w-0 flex-1 rounded-sm border border-neutral-300 bg-white px-3 py-2 text-sm focus:border-[#E60000] focus:outline-none"
          disabled={saving}
          data-testid={`${testId}-new`}
        />
        <button
          type="button"
          onClick={addOption}
          disabled={saving || !newValue.trim()}
          className="inline-flex shrink-0 items-center gap-1 rounded-sm border border-neutral-300 bg-white px-3 py-2 text-[10px] font-semibold uppercase tracking-wider text-neutral-800 hover:bg-neutral-50 disabled:opacity-50"
          data-testid={`${testId}-add`}
        >
          <Plus size={14} weight="bold" />
          Add
        </button>
      </div>

      {manageOpen &&
        createPortal(
          <div
            className="fixed inset-0 z-[7000] flex items-start justify-center overflow-y-auto bg-black/50 p-4 pt-8 backdrop-blur-[2px]"
            data-testid={`${testId}-manage-modal`}
          >
            <div
              role="dialog"
              aria-modal="true"
              className="my-2 w-full max-w-lg rounded-sm border border-neutral-200 bg-white shadow-2xl"
            >
              <div className="flex items-center justify-between border-b border-neutral-200 px-5 py-4">
                <div>
                  <div className="text-[10px] font-semibold uppercase tracking-[0.2em] text-neutral-500">Fleet</div>
                  <div className="font-display text-lg font-bold tracking-tight text-neutral-900">{labels.manageTitle}</div>
                </div>
                <button
                  type="button"
                  onClick={() => {
                    setManageOpen(false);
                    cancelEdit();
                    setReassignMap({});
                  }}
                  className="rounded-sm p-2 hover:bg-neutral-100"
                  aria-label="Close"
                >
                  <X size={18} />
                </button>
              </div>

              <div className="max-h-[min(60vh,420px)] overflow-y-auto p-5">
                {loading ? (
                  <p className="text-xs text-neutral-500">Loading…</p>
                ) : options.length === 0 ? (
                  <p className="text-xs text-neutral-500">No options yet. Add one below.</p>
                ) : (
                  <ul className="space-y-2">
                    {options.map((item) => {
                      const count = usage[item] || 0;
                      const isEditing = editing === item;
                      return (
                        <li
                          key={item}
                          className="flex flex-col gap-2 rounded-sm border border-neutral-200 bg-neutral-50/80 p-3 sm:flex-row sm:items-center sm:justify-between"
                        >
                          <div className="min-w-0 flex-1">
                            {isEditing ? (
                              <input
                                type="text"
                                value={editValue}
                                onChange={(e) => setEditValue(e.target.value)}
                                onKeyDown={(e) => {
                                  if (e.key === "Enter") {
                                    e.preventDefault();
                                    saveEdit();
                                  }
                                  if (e.key === "Escape") cancelEdit();
                                }}
                                className="w-full rounded-sm border border-neutral-300 bg-white px-2 py-1.5 text-sm focus:border-[#E60000] focus:outline-none"
                                autoFocus
                              />
                            ) : (
                              <div className="text-sm font-medium text-neutral-900">{item}</div>
                            )}
                            <div className="text-[10px] uppercase tracking-wider text-neutral-500">
                              {count ? `${count} vehicle${count === 1 ? "" : "s"}` : "Unused"}
                            </div>
                          </div>
                          <div className="flex shrink-0 items-center gap-1">
                            {isEditing ? (
                              <>
                                <button
                                  type="button"
                                  onClick={saveEdit}
                                  disabled={saving}
                                  className="rounded-sm bg-[#E60000] px-3 py-1.5 text-[10px] font-semibold uppercase tracking-wider text-white hover:bg-[#cc0000] disabled:opacity-50"
                                >
                                  Save
                                </button>
                                <button
                                  type="button"
                                  onClick={cancelEdit}
                                  className="rounded-sm border border-neutral-300 px-3 py-1.5 text-[10px] font-semibold uppercase tracking-wider text-neutral-700 hover:bg-white"
                                >
                                  Cancel
                                </button>
                              </>
                            ) : (
                              <>
                                <button
                                  type="button"
                                  onClick={() => startEdit(item)}
                                  disabled={saving}
                                  className="rounded-sm p-2 hover:bg-white"
                                  title="Rename"
                                >
                                  <PencilSimple size={16} />
                                </button>
                                <button
                                  type="button"
                                  onClick={() => deleteOption(item)}
                                  disabled={saving}
                                  className="rounded-sm p-2 text-red-600 hover:bg-red-50"
                                  title="Delete"
                                >
                                  <Trash size={16} />
                                </button>
                              </>
                            )}
                          </div>
                          {!isEditing && count > 0 ? (
                            <div className="sm:col-span-2 sm:w-full">
                              <label className="mb-1 block text-[10px] font-semibold uppercase tracking-wider text-neutral-500">
                                Reassign vehicles before delete
                              </label>
                              <select
                                value={reassignMap[item] || ""}
                                onChange={(e) =>
                                  setReassignMap((prev) => ({ ...prev, [item]: e.target.value }))
                                }
                                className="w-full rounded-sm border border-neutral-300 bg-white px-2 py-1.5 text-xs focus:border-[#E60000] focus:outline-none"
                              >
                                <option value="">Select target…</option>
                                {options
                                  .filter((c) => c !== item)
                                  .map((c) => (
                                    <option key={c} value={c}>
                                      {c}
                                    </option>
                                  ))}
                              </select>
                            </div>
                          ) : null}
                        </li>
                      );
                    })}
                  </ul>
                )}
              </div>

              <div className="border-t border-neutral-200 bg-neutral-50/80 px-5 py-4">
                <p className="text-xs text-neutral-600">{labels.manageHint}</p>
              </div>
            </div>
          </div>,
          document.body,
        )}
    </div>
  );
}
