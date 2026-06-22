import VehicleManagedOptionField from "@/components/cms/VehicleManagedOptionField";

const DEFAULT_TRANSMISSIONS = ["Automatic", "Manual", "Both"];

const LABELS = {
  selectPlaceholder: "Select transmission…",
  manageButton: "Manage options",
  manageTitle: "Transmission types",
  newPlaceholder: "New transmission type",
  optionSingular: "transmission type",
  manageHint:
    "Renaming updates every vehicle using that transmission. Deleting a type in use requires reassigning those vehicles first.",
};

export default function VehicleTransmissionField(props) {
  return (
    <VehicleManagedOptionField
      {...props}
      testId={props.testId ?? "vehicle-transmission"}
      getUrl="/vehicles/transmissions"
      putUrl="/vehicles/transmissions"
      optionKey="transmissions"
      defaultOptions={DEFAULT_TRANSMISSIONS}
      labels={LABELS}
    />
  );
}
