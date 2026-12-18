# Module static-site/v1: inputs. pages is a map of page name to body text.
# Author: Animesh Kumar Dubey

variable "site_name" {
  description = "Name of the site; also the folder its pages are written to."
  type        = string

  validation {
    condition     = can(regex("^[a-z][a-z0-9-]{2,40}$", var.site_name))
    error_message = "site_name must be 3-41 lower-case letters, digits or '-'."
  }
}

variable "output_dir" {
  description = "Folder the site folder is created in (the caller passes \"$${path.root}/out\")."
  type        = string

  validation {
    condition     = length(var.output_dir) > 0
    error_message = "output_dir must not be empty."
  }
}

variable "pages" {
  description = "Page name => body text. v1 interface; v2 takes objects with a title."
  type        = map(string)

  validation {
    condition     = length(var.pages) > 0 && alltrue([for k in keys(var.pages) : can(regex("^[a-z][a-z0-9-]*$", k))])
    error_message = "pages needs at least one entry, keyed by lower-case names."
  }
}
