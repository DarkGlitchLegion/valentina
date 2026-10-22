package model;

import java.util.UUID;

public class User {
    private UUID id;
    private String firstname, middlename, lastname;
    
    public User() {
    
    }
    
    public User(String firsname, String middlename, String lastname) {
        this.id = UUID.randomUUID();
        this.firstname = firstname;
        this.middlename = middlename;
        this.lastname = lastname;
    }

    public UUID getId() {
        return id;
    }

    public String getFirstname() {
        return firstname;
    }

    public String getMiddlename() {
        return middlename;
    }

    public String getLastname() {
        return lastname;
    }
    
    public void setFirstname(String firstname) {
        this.firstname = firstname;
    }
    
    public void setMiddlename(String middlename) {
        this.middlename = middlename;
    }
    
    public void setLastname(String lastname) {
        this.lastname = lastname;
    }
    
}
