import VehicleManagedOptionField from "@/components/cms/VehicleManagedOptionField";

const DEFAULT_CATEGORIES = ["SUV", "Sedan", "Luxury", "Van", "Pickup", "Economy", "Sports", "Truck"];

const LABELS = {
  selectPlaceholder: "Select category…",
  manageButton: "Manage categories",
  manageTitle: "Vehicle categories",
  newPlaceholder: "New category name",
  optionSingular: "category",
  manageHint:
    "Renaming updates every vehicle using that category. Deleting a category in use requires reassigning those vehicles first.",
};

export default function VehicleCategoryField(props) {
  return (
    <VehicleManagedOptionField
      {...props}
      getUrl="/vehicles/categories"
      putUrl="/vehicles/categories"
      optionKey="categories"
      defaultOptions={DEFAULT_CATEGORIES}
      labels={LABELS}
    />
  );
}
