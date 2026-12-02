---
name: php-menu-acl
description: Limit a navigation menu item to specific user roles (e.g., admin-only).
user-invocable: true
model: sonnet
---

## Context
Menu access is controlled via centralized ACL rules in `src/App/AclConfig.php`, not on the navigation element itself. When a user lacks permission for a route, the menu item is hidden and direct access is blocked.

The MMI framework automatically filters navigation items based on user permissions, and also blocks direct URL access to unauthorized routes.

## Key Concepts

### How It Works (4-Part System)
1. **Navigation elements** define module:controller:action targets (e.g., `LabelNavigationConfigElement`)
2. **ACL rules** specify which roles can access which routes (e.g., `allow(ADMIN_ROLE, 'fileadmin:label')`)
3. **Framework integration** applies ACL rules to filter menu visibility
4. **Result**: Only authorized users see the menu item

### ACL Rule Format
Rules follow the pattern: `module:controller` or `module:controller:action`

Examples:
- `fileadmin:label` - Allows access to all actions in label controller
- `fileadmin:label:index` - Allows access only to index action
- `fileadmin` - Wildcard allowing all controllers and actions in module

**Important**: Module names in ACL are lowercase (e.g., `fileadmin` not `FileAdmin`)

### User Roles Available
From `src/User/Model/UserModel.php`:
- `ADMIN_ROLE` = `'admin'`
- `ADMININFEDU_ROLE` = `'admininfedu'`
- `REDACTOR_ROLE` = `'redactor'`
- `CMS_ROLE` = `'cms'`
- `PUBLISHER_ROLE` = `'publisher'`
- `MENAGER_ROLE` = `'menager'`
- `MEMBER_ROLE` = `'member'`
- `GUEST_ROLE` = `'guest'`

## Step-by-Step Implementation

### Step 1: Identify the ACL Route
Find the navigation element and extract the module and controller:

```php
// Example from LabelNavigationConfigElement:
->setModule('fileAdmin')      // becomes 'fileadmin' in ACL
->setController('label')      // becomes ':label' in ACL
->setAction('index')          // optional in ACL rule
```

Result: ACL route is `fileadmin:label`

### Step 2: Add the ACL Rule
In `src/App/AclConfig.php`, find or create a role method:

```php
private function setAdmin(): void
{
    $this->aclInterface
        ->allow(UserModel::ADMIN_ROLE, 'fileadmin:label');
}
```

**Multiple roles?** Add separate lines:
```php
private function setRedactor(): void
{
    $this->aclInterface
        ->allow(UserModel::REDACTOR_ROLE, 'fileadmin:label')
        ->allow(UserModel::REDACTOR_ROLE, 'fileadmin:other');
}
```

### Step 3: Call the Role Method
Ensure the role method is called in `setConfig()`:

```php
public function setConfig(): void
{
    $this->setGuest();
    $this->setPublisher();
    $this->setRedactor();
    $this->setCms();
    $this->setAdmin();        // Add this if not already present
}
```

## Key Files Reference

| Purpose | Location |
|---------|----------|
| Navigation elements | `src/<Module>/Config/NavigationConfigElement.php` |
| ACL rules configuration | `src/App/AclConfig.php` |
| Role constants | `src/User/Model/UserModel.php` |
| Framework ACL implementation | `vendor/mmi/mmi/src/Mmi/Security/Acl.php` |
| Initialization | `src/App/AppEventInterceptor.php` (initializes AclConfig) |

## Important Notes

1. **Menu Visibility**: Only users with explicit `allow()` rules see the menu item
2. **Hierarchical Matching**: System supports hierarchical matching (`fileadmin:label` covers all actions)
3. **Deny Rules**: Use `deny()` to explicitly block access even after `allow()`
4. **No Implicit Admin**: Admin role does NOT auto-access everything—requires explicit rules
5. **Lowercase Module Names**: Always use lowercase in ACL (framework converts automatically)

## Complete Example: Restricting Label Management to Admin Only

**Given**: Navigation element in `src/FileAdmin/Config/LabelNavigationConfigElement.php`:
```php
->setModule('fileAdmin')
->setController('label')
->setAction('index')
```

**Solution**:

1. Open `src/App/AclConfig.php`
2. Add or update the `setAdmin()` method:
```php
private function setAdmin(): void
{
    $this->aclInterface
        ->allow(UserModel::ADMIN_ROLE, 'fileadmin:label');
}
```
3. Call it from `setConfig()`:
```php
public function setConfig(): void
{
    // ... existing role setups
    $this->setAdmin();
}
```

**Result**: Only admin users see the "Etykiety" menu and can access label management. Other users won't see the menu item at all, and direct URL access is blocked.

## Troubleshooting

| Issue | Solution |
|-------|----------|
| Menu still shows for non-admin | Check module name is lowercase in ACL rule |
| Menu doesn't show for admin | Verify `setAdmin()` is called in `setConfig()` |
| Different role needs access | Add `->allow(UserModel::OTHER_ROLE, 'module:controller')` |
| Need to deny specific action | Use `->deny(UserModel::ROLE, 'module:controller:action')` |

## Related Skills
- None yet—this is foundational for menu/ACL work

## Implementation Checklist
- [ ] Identified the module:controller from navigation element
- [ ] Converted to lowercase ACL format (e.g., `fileadmin:label`)
- [ ] Added `allow()` rule to appropriate role method in `AclConfig.php`
- [ ] Verified role method is called from `setConfig()`
- [ ] Tested menu visibility for different user roles

