import type { ComponentPropsWithoutRef, ReactNode } from "react";

export function FormField({
  label,
  children,
}: {
  label: string;
  children: ReactNode;
}) {
  return (
    <label className="form-field">
      <span>{label}</span>
      {children}
    </label>
  );
}

export function InputField({
  label,
  storedPassword = false,
  placeholder = storedPassword ? "****" : " ",
  ...input
}: ComponentPropsWithoutRef<"input"> & {
  label: string;
  storedPassword?: boolean;
}) {
  return (
    <label className="form-field floating-field">
      <input {...input} placeholder={placeholder} />
      <span>{label}</span>
    </label>
  );
}
