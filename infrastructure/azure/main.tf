resource "azurerm_resource_group" "runner" {
  name     = "${var.name}-rg"
  location = var.region
  tags     = { project = "model-runner-compute" }
}

resource "azurerm_virtual_network" "runner" {
  name                = "${var.name}-vnet"
  resource_group_name = azurerm_resource_group.runner.name
  location            = azurerm_resource_group.runner.location
  address_space       = ["10.70.0.0/16"]
}

resource "azurerm_subnet" "runner" {
  name                 = "inference"
  virtual_network_name = azurerm_virtual_network.runner.name
  resource_group_name  = azurerm_resource_group.runner.name
  address_prefixes     = ["10.70.0.0/24"]
}

resource "azurerm_network_security_group" "runner" {
  name                = "${var.name}-nsg"
  resource_group_name = azurerm_resource_group.runner.name
  location            = azurerm_resource_group.runner.location

  security_rule {
    name                       = "operator"
    priority                   = 100
    direction                  = "Inbound"
    access                     = "Allow"
    protocol                   = "Tcp"
    source_port_range          = "*"
    destination_port_ranges    = var.gateway ? ["22", "8443"] : ["22"]
    source_address_prefix      = var.client_cidr
    destination_address_prefix = "*"
  }

  # Override Azure's default AllowVnetInBound even for future VNet peers.
  security_rule {
    name                       = "deny-rest"
    priority                   = 200
    direction                  = "Inbound"
    access                     = "Deny"
    protocol                   = "*"
    source_port_range          = "*"
    destination_port_range     = "*"
    source_address_prefix      = "*"
    destination_address_prefix = "*"
  }
}

resource "azurerm_public_ip" "runner" {
  name                = "${var.name}-ip"
  resource_group_name = azurerm_resource_group.runner.name
  location            = azurerm_resource_group.runner.location
  allocation_method   = "Static"
  sku                 = "Standard"
}

resource "azurerm_network_interface" "runner" {
  name                           = "${var.name}-nic"
  resource_group_name            = azurerm_resource_group.runner.name
  location                       = azurerm_resource_group.runner.location
  accelerated_networking_enabled = true

  ip_configuration {
    name                          = "primary"
    subnet_id                     = azurerm_subnet.runner.id
    private_ip_address_allocation = "Dynamic"
    public_ip_address_id          = azurerm_public_ip.runner.id
  }
}

resource "azurerm_network_interface_security_group_association" "runner" {
  network_interface_id      = azurerm_network_interface.runner.id
  network_security_group_id = azurerm_network_security_group.runner.id
}

resource "azurerm_linux_virtual_machine" "runner" {
  depends_on                      = [azurerm_network_interface_security_group_association.runner]
  name                            = var.name
  resource_group_name             = azurerm_resource_group.runner.name
  location                        = azurerm_resource_group.runner.location
  size                            = var.instance_type
  network_interface_ids           = [azurerm_network_interface.runner.id]
  admin_username                  = "ubuntu"
  disable_password_authentication = true
  tags                            = azurerm_resource_group.runner.tags

  admin_ssh_key {
    username   = "ubuntu"
    public_key = trimspace(var.ssh_public_key)
  }

  os_disk {
    caching              = "ReadWrite"
    storage_account_type = "Premium_LRS"
    disk_size_gb         = var.disk_gb
  }

  source_image_reference {
    publisher = "Canonical"
    offer     = "ubuntu-24_04-lts"
    sku       = "server"
    version   = "latest"
  }
}

output "public_ip" {
  value = azurerm_public_ip.runner.ip_address
}

output "instance_id" {
  value = azurerm_linux_virtual_machine.runner.name
}

output "ssh_user" {
  value = azurerm_linux_virtual_machine.runner.admin_username
}

output "resource_group" {
  value = azurerm_resource_group.runner.name
}
