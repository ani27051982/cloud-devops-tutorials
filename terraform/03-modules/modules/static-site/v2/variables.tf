# Module static-site/v2: inputs. Breaking change from v1: every page is an object with a title.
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
  description = "Page name => { title, body }. v2 interface (v1 took a plain body string)."
  type = map(object({
    title = string
    body  = string
  }))

  validation {
    condition     = length(var.pages) > 0 && alltrue([for k in keys(var.pages) : can(regex("^[a-z][a-z0-9-]*$", k))])
    error_message = "pages needs at least one entry, keyed by lower-case names."
  }

  validation {
    condition     = !contains(keys(var.pages), "index")
    error_message = "\"index\" is reserved: v2 generates index.html itself."
  }
}
